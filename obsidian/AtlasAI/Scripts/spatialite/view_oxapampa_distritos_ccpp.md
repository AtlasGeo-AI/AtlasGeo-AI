# view_oxapampa_distritos_ccpp

- servidor: `spatialite`
- fecha: 2026-08-14 12:47
- ruta: `C:\Users\cesar\.atlasai\generated_scripts\spatialite\view_oxapampa_distritos_ccpp.py`
- descripción: Script 'view_oxapampa_distritos_ccpp' validado en el sandbox (spatialite).
- dependencias: SCRIPT_ID, DESCRIPTION, INPUTS, OUTPUTS, DEPENDENCIES, EPSG_TARGET

## Código

```python

import sqlite3

DB_PATH = r"D:\VECTORES.gpkg"

con = sqlite3.connect(DB_PATH)
con.enable_load_extension(True)

# Intentar cargar mod_spatialite
spatialite_ok = False
for ext in ["mod_spatialite", "mod_spatialite.so", "mod_spatialite.dll"]:
    try:
        con.load_extension(ext)
        spatialite_ok = True
        print(f"mod_spatialite cargado: {ext}")
        break
    except Exception:
        pass

if not spatialite_ok:
    print("[INFO] mod_spatialite no disponible → view sin filtro espacial ST_Within.")

cur = con.cursor()

# ── Verificar tablas ──────────────────────────────────────────────────────────
cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('distritos','ccpp_pasco18S')")
tablas = [r[0] for r in cur.fetchall()]
print(f"Tablas encontradas: {tablas}")
assert set(tablas) == {'distritos', 'ccpp_pasco18S'}, "Faltan tablas"

# ── Muestra distritos Oxapampa ────────────────────────────────────────────────
cur.execute("SELECT UBIGEO, NOMBDIST, POBTOTAL FROM distritos WHERE NOMBPROV='OXAPAMPA' ORDER BY NOMBDIST")
rows = cur.fetchall()
print(f"\nDistritos de Oxapampa ({len(rows)}):")
for r in rows:
    print(f"  {r[0]} | {r[1]:25s} | pob={r[2]}")

# ── Muestra centros poblados ──────────────────────────────────────────────────
cur.execute("SELECT COUNT(*) FROM ccpp_pasco18S")
print(f"\nTotal ccpp_pasco18S: {cur.fetchone()[0]}")

# ── Eliminar view previo ──────────────────────────────────────────────────────
cur.execute("DROP VIEW IF EXISTS v_oxapampa_distritos_ccpp")
con.commit()

# ── Crear view ────────────────────────────────────────────────────────────────
# Con mod_spatialite: filtro ST_Within para ccpp dentro de Oxapampa.
# Sin él: view incluye todos los ccpp_pasco18S (filtro espacial aplicas en QGIS).

if spatialite_ok:
    view_sql = """
CREATE VIEW v_oxapampa_distritos_ccpp AS

SELECT
    d.fid        AS id,
    'distrito'   AS tipo,
    d.UBIGEO     AS ubigeo,
    d.NOMBDIST   AS nombre,
    d.NOMBPROV   AS provincia,
    d.NOMBDEP    AS departamento,
    CAST(d.POBTOTAL  AS INTEGER) AS pob_total,
    d.DENSIDAD   AS densidad,
    d.geom       AS geom
FROM distritos d
WHERE d.NOMBPROV = 'OXAPAMPA'

UNION ALL

SELECT
    c.fid        AS id,
    'ccpp'       AS tipo,
    NULL         AS ubigeo,
    c.Name       AS nombre,
    'OXAPAMPA'   AS provincia,
    'PASCO'      AS departamento,
    NULL         AS pob_total,
    NULL         AS densidad,
    c.geom       AS geom
FROM ccpp_pasco18S c
WHERE ST_Within(
    c.geom,
    (SELECT ST_Union(geom) FROM distritos WHERE NOMBPROV = 'OXAPAMPA')
)
"""
else:
    # Sin mod_spatialite: filtro solo por atributos del nombre
    # (los ccpp_pasco18S ya son de Pasco; el usuario aplica filtro espacial en QGIS)
    view_sql = """
CREATE VIEW v_oxapampa_distritos_ccpp AS

SELECT
    d.fid        AS id,
    'distrito'   AS tipo,
    d.UBIGEO     AS ubigeo,
    d.NOMBDIST   AS nombre,
    d.NOMBPROV   AS provincia,
    d.NOMBDEP    AS departamento,
    CAST(d.POBTOTAL AS INTEGER) AS pob_total,
    d.DENSIDAD   AS densidad,
    d.geom       AS geom
FROM distritos d
WHERE d.NOMBPROV = 'OXAPAMPA'

UNION ALL

SELECT
    c.fid        AS id,
    'ccpp'       AS tipo,
    NULL         AS ubigeo,
    c.Name       AS nombre,
    'OXAPAMPA'   AS provincia,
    'PASCO'      AS departamento,
    NULL         AS pob_total,
    NULL         AS densidad,
    c.geom       AS geom
FROM ccpp_pasco18S c
"""

cur.execute(view_sql)
con.commit()
print("\n✓ View 'v_oxapampa_distritos_ccpp' creado.")

# ── Verificar en sqlite_master ────────────────────────────────────────────────
cur.execute("SELECT name, sql FROM sqlite_master WHERE type='view' AND name='v_oxapampa_distritos_ccpp'")
row = cur.fetchone()
assert row is not None, "View no encontrado en sqlite_master"
print(f"Verificación sqlite_master: OK → {row[0]}")

# ── Conteo por tipo ───────────────────────────────────────────────────────────
cur.execute("SELECT tipo, COUNT(*) FROM v_oxapampa_distritos_ccpp GROUP BY tipo")
for tipo, n in cur.fetchall():
    print(f"  {tipo}: {n} registros")

# ── Registrar en gpkg_contents para que QGIS lo detecte ──────────────────────
try:
    cur.execute("""
        INSERT OR REPLACE INTO gpkg_contents
            (table_name, data_type, identifier, description, srs_id)
        VALUES (
            'v_oxapampa_distritos_ccpp',
            'features',
            'v_oxapampa_distritos_ccpp',
            'Distritos + centros poblados de la provincia Oxapampa, Pasco',
            32718
        )
    """)
    con.commit()
    print("✓ Registrado en gpkg_contents → visible en QGIS.")
except Exception as e:
    print(f"[INFO] gpkg_contents no actualizado: {e}")

# ── Resumen ───────────────────────────────────────────────────────────────────
print(f"\nBase de datos : {DB_PATH}")
print(f"mod_spatialite: {'disponible' if spatialite_ok else 'NO disponible (filtro espacial en QGIS)'}")
print("Script finalizado correctamente.")

con.close()
```
