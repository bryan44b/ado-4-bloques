# ADO — Recolector en 4 Bloques (Horarios + Precios reales, sin asientos libres)

Proyecto 100% independiente de `ado_monitor`. Divide las **4,749 rutas** de las 4 marcas (`ADO`, `ADO GL`, `ADO Platino`, `AU`) en **4 bloques balanceados** (~1,187 rutas cada uno) para que 4 integrantes del equipo recolecten 1 día (`2026-12-14`) en paralelo (~1h 20m cada quien).

## Qué extrae
- `ruta_id`, `origen_terminal`, `destino_terminal`, `fecha_viaje`
- `hora_salida`, `hora_llegada`, `duracion`
- `marca` (y bandera `es_4_marcas` para filtrar `ADO`, `ADO GL`, `ADO PLATINO`, `AU`)
- `precio_base` y `precio_promo`
- *(No extrae `asientos_libres`)*

## Instalación (una sola vez por persona)
```powershell
pip install -r requirements.txt
playwright install chromium
```

## Ejecución (1 script por persona)
- Persona 1: `python bloque_1.py` *(genera `salidas/ado_bloque_1.db`, 1,188 rutas)*
- Persona 2: `python bloque_2.py` *(genera `salidas/ado_bloque_2.db`, 1,187 rutas)*
- Persona 3: `python bloque_3.py` *(genera `salidas/ado_bloque_3.db`, 1,187 rutas)*
- Persona 4: `python bloque_4.py` *(genera `salidas/ado_bloque_4.db`, 1,187 rutas)*

### Opciones útiles
- Prueba rápida de 5 rutas viendo el navegador:
  ```powershell
  python bloque_1.py --visible --limit 5
  ```
- Si se corta la luz o el internet, vuelve a correr el mismo `python bloque_X.py`: **reanuda automáticamente** donde se quedó.
- Si aparece un CAPTCHA o bloqueo, el script se detiene limpio sin intentar evadirlo.

## Unir las 4 bases al terminar
Coloca `ado_bloque_1.db`, `ado_bloque_2.db`, `ado_bloque_3.db` y `ado_bloque_4.db` dentro de la carpeta `salidas/` y corre:
```powershell
python unir_bloques.py
```
Esto genera `salidas/ado_completo_1dia.db` y `salidas/corridas_reales_1dia.csv` listos para replicar a los 77 días (`2026-12-14` – `2027-02-28`).
