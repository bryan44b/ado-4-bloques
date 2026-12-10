# -*- coding: utf-8 -*-
"""
Motor independiente de recolección de horarios y precios en https://www.ado.com.mx
Extrae: ruta_id, origen, destino, fecha_viaje, hora_salida, hora_llegada, duracion,
        marca, precio_base y precio_promo (sin asientos libres).
Guarda progreso incremental en SQLite para poder pausar y reanudar sin repetir rutas.
"""
import argparse
import csv
import os
import re
import sqlite3
import sys
import time
import unicodedata
from datetime import datetime
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SALIDAS_DIR = os.path.join(BASE_DIR, "salidas")
os.makedirs(SALIDAS_DIR, exist_ok=True)

TARGET_DATE = "2026-12-14"
DELAY_SECONDS = 2.5
MARCAS_OBJETIVO = {"ADO", "ADO GL", "ADO PLATINO", "AU"}


def slugify(text: str) -> str:
    s = text.strip().lower()
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s


def init_db(db_path: str, csv_path: str, fecha_viaje: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS queue (
            ruta_id             INTEGER PRIMARY KEY,
            nombre_ruta         TEXT NOT NULL,
            origen_terminal_id  INTEGER,
            origen_terminal     TEXT NOT NULL,
            origen_ciudad       TEXT,
            origen_estado       TEXT,
            destino_terminal_id INTEGER,
            destino_terminal    TEXT NOT NULL,
            destino_ciudad      TEXT,
            destino_estado      TEXT,
            status              TEXT NOT NULL DEFAULT 'pending',
            trips_found         INTEGER NOT NULL DEFAULT 0,
            last_error          TEXT,
            updated_at          TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS corridas_reales (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            ruta_id             INTEGER NOT NULL,
            origen_terminal_id  INTEGER,
            destino_terminal_id INTEGER,
            origen_terminal     TEXT,
            destino_terminal    TEXT,
            fecha_viaje         TEXT NOT NULL,
            hora_salida         TEXT NOT NULL,
            hora_llegada        TEXT,
            duracion            TEXT,
            marca               TEXT,
            es_4_marcas         INTEGER NOT NULL DEFAULT 0,
            precio_base         REAL,
            precio_promo        REAL,
            scraped_at          TEXT NOT NULL,
            UNIQUE(ruta_id, fecha_viaje, hora_salida, marca, precio_base, precio_promo)
        )
    """)
    cur.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    cur.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('fecha_viaje', ?)", (fecha_viaje,))
    cur.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('csv_origen', ?)", (os.path.basename(csv_path),))

    # Cargar cola solo si aún no están cargadas las rutas del CSV
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            cur.execute("""
                INSERT OR IGNORE INTO queue (
                    ruta_id, nombre_ruta, origen_terminal_id, origen_terminal,
                    origen_ciudad, origen_estado, destino_terminal_id,
                    destino_terminal, destino_ciudad, destino_estado
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                int(row["ruta_id"]),
                row["nombre_ruta"],
                int(row["origen_terminal_id"]),
                row["origen_terminal"],
                row["origen_ciudad"],
                row["origen_estado"],
                int(row["destino_terminal_id"]),
                row["destino_terminal"],
                row["destino_ciudad"],
                row["destino_estado"],
            ))
    conn.commit()
    return conn


def normalizar_marca(raw: str) -> tuple[str, int]:
    t = (raw or "").upper().strip()
    if "PLATINO" in t:
        return "ADO PLATINO", 1
    if "ADO GL" in t or "EJECUTIVO" in t:
        return "ADO GL", 1
    if t == "AU" or "AUTOBUSES UNIDOS" in t or re.search(r"\bAU\b", t):
        return "AU", 1
    if "AEROPUERTO" in t:
        return "ADO AEROPUERTO", 0
    if "CONECTA" in t:
        return "ADO CONECTA", 0
    if "ADO" in t:
        return "ADO", 1
    return (raw.strip() if raw else "SIN_MARCA"), 0


def parse_price(txt: str):
    if not txt:
        return None
    m = re.search(r"\$\s*([\d,]+(?:\.\d{1,2})?)", txt)
    if not m:
        return None
    return float(m.group(1).replace(",", ""))


def extract_trips_from_page(page) -> list[dict]:
    """Extrae horarios, duración, marca y precios desde las tarjetas visibles en ado.com.mx."""
    raw_cards = page.evaluate("""() => {
        const results = [];
        // Buscar contenedores de corrida que muestren al menos dos horas HH:MM y un precio $
        const candidates = Array.from(document.querySelectorAll('article, [class*="trip"], [class*="corrida"], [class*="card"], [class*="result"], li, div'));
        const seen = new Set();
        for (const el of candidates) {
            const txt = (el.innerText || '').trim();
            if (txt.length < 25 || txt.length > 900) continue;
            const times = txt.match(/\\b\\d{2}:\\d{2}\\b/g);
            const prices = txt.match(/\\$\\s*[\\d,]+(?:\\.\\d{1,2})?/g);
            if (!times || times.length < 2 || !prices || prices.length < 1) continue;
            // Evitar contenedores padres que agrupan múltiples corridas
            if (times.length > 4) continue;
            const key = times.slice(0, 2).join('|') + '|' + prices.join('|');
            if (seen.has(key)) continue;
            seen.add(key);

            let brand = '';
            const imgs = Array.from(el.querySelectorAll('img'));
            for (const im of imgs) {
                const alt = (im.getAttribute('alt') || '') + ' ' + (im.getAttribute('src') || '');
                if (/platino|gl|au|ado|occ|estrella|diamante|colon|texcoco/i.test(alt)) {
                    brand = alt;
                    break;
                }
            }
            const durMatch = txt.match(/(\\d{1,2}\\s*h\\s*\\d{0,2}\\s*m|\\d{1,2}:\\d{2}\\s*h)/i);
            results.push({
                hora_salida: times[0],
                hora_llegada: times[1],
                duracion: durMatch ? durMatch[0] : '',
                prices: prices,
                brand_raw: brand,
                snippet: txt.slice(0, 240)
            });
        }
        return results;
    }""")

    trips = []
    for c in raw_cards:
        p_vals = [parse_price(p) for p in c["prices"]]
        p_vals = [v for v in p_vals if v is not None and v > 0]
        if not p_vals:
            continue
        precio_base = max(p_vals)
        precio_promo = min(p_vals) if len(p_vals) > 1 else precio_base
        marca, es_4 = normalizar_marca(c["brand_raw"] or c["snippet"])
        trips.append({
            "hora_salida": c["hora_salida"],
            "hora_llegada": c["hora_llegada"],
            "duracion": c["duracion"],
            "marca": marca,
            "es_4_marcas": es_4,
            "precio_base": precio_base,
            "precio_promo": precio_promo,
        })
    return trips


def check_captcha_or_block(page) -> bool:
    txt = (page.content() or "").lower()
    signals = ["captcha", "verify you are human", "cf-turnstile", "access denied", "cloudflare"]
    return any(s in txt for s in signals)


def run_block(block_num: int, fecha_viaje: str = TARGET_DATE, headless: bool = True, limit: int = 0):
    csv_path = os.path.join(BASE_DIR, "bloques", f"bloque_{block_num}.csv")
    db_path = os.path.join(SALIDAS_DIR, f"ado_bloque_{block_num}.db")
    if not os.path.exists(csv_path):
        print(f"ERROR: No existe {csv_path}")
        sys.exit(1)

    conn = init_db(db_path, csv_path, fecha_viaje)
    cur = conn.cursor()

    q_sql = """
        SELECT ruta_id, origen_terminal_id, origen_terminal, destino_terminal_id, destino_terminal
        FROM queue
        WHERE status IN ('pending', 'error')
        ORDER BY ruta_id
    """
    if limit > 0:
        q_sql += f" LIMIT {int(limit)}"
    pending = cur.execute(q_sql).fetchall()
    total_all = cur.execute("SELECT COUNT(*) FROM queue").fetchone()[0]
    done_before = cur.execute("SELECT COUNT(*) FROM queue WHERE status IN ('done', 'no_trips')").fetchone()[0]

    print(f"=== BLOQUE {block_num} | Fecha: {fecha_viaje} | Progreso previo: {done_before}/{total_all} | Pendientes hoy: {len(pending)} ===")
    if not pending:
        print("¡Este bloque ya está 100% terminado!")
        conn.close()
        return

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context(locale="es-MX", viewport={"width": 1280, "height": 800})
        page = context.new_page()

        for idx, (rid, orig_tid, orig_term, dest_tid, dest_term) in enumerate(pending, start=1):
            url = f"https://www.ado.com.mx/viajes/terminal-{slugify(orig_term)}-a-terminal-{slugify(dest_term)}/?fechaIda={fecha_viaje}"
            now_iso = datetime.now().isoformat(timespec="seconds")
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(3000)

                if check_captcha_or_block(page):
                    print(f"\n[DETENIDO] Se detectó CAPTCHA o bloqueo en ruta_id={rid} ({orig_term} -> {dest_term}).")
                    print("Espera unos minutos y vuelve a ejecutar el script; continuará justo donde se quedó.")
                    break

                trips = extract_trips_from_page(page)
                inserted = 0
                for t in trips:
                    cur.execute("""
                        INSERT OR IGNORE INTO corridas_reales (
                            ruta_id, origen_terminal_id, destino_terminal_id,
                            origen_terminal, destino_terminal, fecha_viaje,
                            hora_salida, hora_llegada, duracion, marca, es_4_marcas,
                            precio_base, precio_promo, scraped_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        rid, orig_tid, dest_tid, orig_term, dest_term, fecha_viaje,
                        t["hora_salida"], t["hora_llegada"], t["duracion"],
                        t["marca"], t["es_4_marcas"], t["precio_base"], t["precio_promo"], now_iso
                    ))
                    inserted += cur.rowcount

                st = "done" if trips else "no_trips"
                cur.execute(
                    "UPDATE queue SET status=?, trips_found=?, last_error=NULL, updated_at=? WHERE ruta_id=?",
                    (st, len(trips), now_iso, rid),
                )
                conn.commit()
                print(f"[{idx}/{len(pending)}] ruta_id={rid} ({orig_term} -> {dest_term}) -> {len(trips)} corridas ({inserted} nuevas)")

            except PWTimeout:
                cur.execute("UPDATE queue SET status='error', last_error='timeout', updated_at=? WHERE ruta_id=?", (now_iso, rid))
                conn.commit()
                print(f"[{idx}/{len(pending)}] ruta_id={rid} -> TIMEOUT (se reintentará al reanudar)")
            except Exception as ex:
                cur.execute("UPDATE queue SET status='error', last_error=?, updated_at=? WHERE ruta_id=?", (str(ex)[:200], now_iso, rid))
                conn.commit()
                print(f"[{idx}/{len(pending)}] ruta_id={rid} -> ERROR: {ex}")

            time.sleep(DELAY_SECONDS)

        browser.close()
    conn.close()
    print(f"Base guardada en: {db_path}")


def cli_main(default_block: int):
    ap = argparse.ArgumentParser(description=f"Scraper ADO Bloque {default_block}")
    ap.add_argument("--fecha", default=TARGET_DATE, help="Fecha YYYY-MM-DD (default: 2026-12-14)")
    ap.add_argument("--visible", action="store_true", help="Mostrar ventana del navegador")
    ap.add_argument("--limit", type=int, default=0, help="Límite de rutas para prueba rápida (0 = todas)")
    args = ap.parse_args()
    run_block(default_block, fecha_viaje=args.fecha, headless=not args.visible, limit=args.limit)
