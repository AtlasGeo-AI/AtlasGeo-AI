---
name: gis-fotogrametria-metashape-odm
description: >
  Usar este skill para procesar fotos aéreas (drone/UAV) o terrestres en ortomosaico,
  DEM/DSM y nube de puntos con Metashape o ODM. Activar cuando el usuario mencione:
  fotogrametría, ortomosaico, ortofoto, drone, dron, UAV, reconstrucción 3D, nube densa,
  Metashape, Agisoft, ODM, OpenDroneMap, WebODM, levantamiento con fotos. Usa las tools de
  los MCP `metashape` y `odm`: NO escribas scripts de fotogrametría.
---

# Fotogrametría con Metashape u ODM

## 1. Elegir motor

| Situación | Motor |
|---|---|
| El usuario tiene licencia Pro de Agisoft y `METASHAPE_PYTHON_PATH`/`METASHAPE_EXE` en `.env` | **metashape** |
| Hay un NodeODM/WebODM accesible (por defecto `http://localhost:3000`) | **odm** |
| Ninguno configurado | Explica qué falta (ver `.env.example`) y no intentes programarlo |

## 2. Metashape (MCP `metashape`)

1. `metashape_check` — confirma versión y licencia. Si `available=false`, informa el `error` al usuario.
2. `list_photos(photos_dir)` — comprueba cuántas fotos hay (mínimo 3, recomendado ≥ 20 con 70–80 % de solape).
3. `process_photos(photos_dir, output_dir, name, quality, products, crs_epsg)`
   - `quality`: `low` (prueba rápida) → `medium` (por defecto) → `high` (entrega final).
   - `crs_epsg`: usa el EPSG proyectado local (UTM) si el usuario lo pide; si no, se omite.
   - Devuelve un `job_id`: el proceso corre en segundo plano (minutos a horas).
4. `get_job_status(job_id)` — repite con calma (no en bucle apretado). Estados: `running`,
   `done`, `error`, `cancelled`, `stalled`. Al terminar trae las rutas de DEM, ortomosaico,
   nube `.las`, reporte PDF y proyecto `.psx`.
5. Si falla con «cámaras alineadas»: faltan fotos o solape; sugiere volar de nuevo o probar `quality=high`.

## 3. ODM (MCP `odm`)

1. `start_reconstruction(images_dir, options={"dsm": true})` → `task_id`.
2. `get_task_status(task_id)` para el avance; si falla, `get_task_output(task_id)` muestra el log.
3. `download_outputs(task_id, output_dir)` al terminar; luego `remove_task` solo si el usuario lo pide.
4. `cancel_task(task_id)` detiene una tarea en curso.

## 4. Después de procesar

- Registra los productos en el workspace (`atlas-ai workspace put` o copiando a su carpeta) para que queden catalogados.
- **Nube de puntos** → flujo LiDAR (`las_info`, `classify_ground`, `canopy_height_model`).
- **DEM/ortomosaico** → QGIS (`run_processing`: pendiente `gdal:slope`, curvas `gdal:contour`).
- Cierra con `generate_job_report` (reporte automático; no lo redactes tú).

## 5. Reglas

- Las fotos originales **nunca** se modifican: toda salida va a `output_dir`.
- No sobrescribas un proyecto existente salvo que el usuario lo pida (`overwrite=true`).
- El MCP de Metashape se probó con un módulo simulado; en la primera ejecución real verifica con `metashape_check`.
