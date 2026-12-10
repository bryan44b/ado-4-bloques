# -*- coding: utf-8 -*-
"""
Une las 4 bases SQLite (salidas/ado_bloque_1.db .. ado_bloque_4.db) en una sola base
salidas/ado_completo_1dia.db y exporta salidas/corridas_reales_1dia.csv.
"""
import csv
import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SALIDAS_DIR = os.path.join(BASE_DIR, "salidas")
OUT_DB = os.path.join(SALIDAS_DIR, "ado_completo_1dia.db")
OUT_CSV = os.path.join(SALIDAS_DIR, "corridas_reales_1dia.csv")

if os.path.exists(OUT_DB):
    os.remove(OUT_DB)

dst = sqlite3.connect(OUT_DB)
dcur = dst.cursor()
dcur.execute("""
    CREATE TABLE corridas_reales (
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

found = 0
for b in (1, 2, 3, 4):
    p = os.path.join(SALIDAS_DIR, f"ado_bloque_{b}.db")
    if not os.path.exists(p):
        print(f"  [Aviso] Falta {os.path.basename(p)}")
        continue
    found += 1
    src = sqlite3.connect(p)
    rows = src.execute("""
        SELECT ruta_id, origen_terminal_id, destino_terminal_id,
               origen_terminal, destino_terminal, fecha_viaje,
               hora_salida, hora_llegada, duracion, marca, es_4_marcas,
               precio_base, precio_promo, scraped_at
        FROM corridas_reales
    """).fetchall()
    dcur.executemany("""
        INSERT OR IGNORE INTO corridas_reales (
            ruta_id, origen_terminal_id, destino_terminal_id,
            origen_terminal, destino_terminal, fecha_viaje,
            hora_salida, hora_llegada, duracion, marca, es_4_marcas,
            precio_base, precio_promo, scraped_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, rows)
    src.close()
    print(f"  Importado ado_bloque_{b}.db: {len(rows):,} filas")

dst.commit()

tot = dcur.execute("SELECT COUNT(*) FROM corridas_reales").fetchone()[0]
tot4 = dcur.execute("SELECT COUNT(*) FROM corridas_reales WHERE es_4_marcas = 1").fetchone()[0]
rutas_ok = dcur.execute("SELECT COUNT(DISTINCT ruta_id) FROM corridas_reales").fetchone()[0]

# Exportar CSV limpio
all_rows = dcur.execute("""
    SELECT ruta_id, origen_terminal_id, destino_terminal_id,
           origen_terminal, destino_terminal, fecha_viaje,
           hora_salida, hora_llegada, duracion, marca, es_4_marcas,
           precio_base, precio_promo, scraped_at
    FROM corridas_reales
    ORDER BY ruta_id, hora_salida
""").fetchall()

with open(OUT_CSV, "w", encoding="utf-8", newline="") as f:
    w = csv.writer(f)
    w.writerow([
        "ruta_id", "origen_terminal_id", "destino_terminal_id",
        "origen_terminal", "destino_terminal", "fecha_viaje",
        "hora_salida", "hora_llegada", "duracion", "marca", "es_4_marcas",
        "precio_base", "precio_promo", "scraped_at"
    ])
    w.writerows(all_rows)

dst.close()
print(f"\nUNIÓN COMPLETA ({found}/4 bloques):")
print(f"  Total corridas únicas : {tot:,} (de las 4 marcas ADO/GL/Platino/AU: {tot4:,})")
print(f"  Rutas con horarios    : {rutas_ok:,}")
print(f"  Base unificada        : {OUT_DB}")
print(f"  CSV exportado         : {OUT_CSV}")
