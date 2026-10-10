# Plan por fases: GEE → Colab → Supabase

Regla del dueño: **no se pasa a la fase siguiente hasta terminar la actual** (código + tests + verificado en vivo
+ commit). Este archivo es la fuente de verdad si se cierra la sesión: actualizar el estado al terminar cada paso.

Objetivo común: gastar poco recurso de la laptop. La laptop prepara y revisa; el cómputo pesado va a la nube.

## Estado

| Fase | Qué | Estado |
|---|---|---|
| 0 | Planetary Computer en `search_stac` (MODIS, Landsat L1, Sentinel-3/5P, HLS) + NoData en índices | HECHO (sin commit al 2026-10-10) |
| 1 | **Google Earth Engine** (procesar en los servidores de Google, descargar solo el resultado) | PROBADO EN VIVO (proyecto del dueño); falta commit y prueba del flujo WebUI en navegador |
| 2 | **Colab** (entrenar ML y geoestadística fuera de la laptop) | PENDIENTE |
| 3 | **Supabase** | PENDIENTE (alcance por definir con el dueño al llegar) |

## Fase 1 — GEE

Decisiones:
- Autenticación: OAuth en el navegador (`ee.Authenticate`, modo localhost). La primera vez se abre la página de Google
  para iniciar sesión; las credenciales quedan en el perfil de `earthengine-api`. Además se pide el **ID del proyecto
  de Google Cloud** (obligatorio para `ee.Initialize`), que se guarda en `~/.atlasai/gee.json`.
- Interfaz: pestaña **GEE** en la WebUI (estado, "Conectar con Google", proyecto, "Procesar en GEE") y comandos
  `atlas-ai gee status|login|project|verify`.
- MCP `gee` (builtin, degrada con mensaje claro si falta `earthengine-api` o no hay login): `gee_status`,
  `gee_search`, `gee_composite`, `gee_timeseries`. Descarga directa limitada (~32 MB por petición, límite de GEE).
- Cuota no comercial (desde 2026-04-27): Community 150 EECU-h/mes. Verificar en la consola de Cloud.

Hecho cuando: login desde WebUI y CLI funcionan; las 4 tools probadas en vivo con una cuenta real; tests offline
con `ee` simulado; skill de uso en `builtin_skills`; documentado en COMANDOS.md; commit.

Avance (2026-10-10): hecho `tools/gee_auth.py`, MCP `builtin_mcps/gee/server.py` (5 tools), ruta + vista WebUI
(pestaña «Google Earth Engine»), `atlas-ai gee ...`, skill `teledeteccion-procesamiento-en-la-nube`, experto
teledeteccion con el MCP, COMANDOS.md, 32 tests offline (suite completa 530 pasaron).

Segunda iteracion (2026-10-10): region por poligono de archivo (+filtro por atributo), `gee_preview` con mapa
(Leaflet vendorizado) + estadisticas + codigo JS/Python en la WebUI, recetas guardadas en `~/.atlasai/gee/recipes`
(`gee_list_recipes`), asset propio de GEE (`sensor=asset:<id>`), exportar a Drive. Probado en vivo con
`proyecto1-340315`: search (5 escenas), preview (NDVI medio 0.74), composite local (GeoTIFF 1114x1114 valido) y serie.
Limite conocido: un raster local del usuario no se sube a GEE sin bucket de Cloud Storage (solo assets ya subidos).

PENDIENTE para cerrar la fase (version anterior de la lista, mantenida como referencia):
1. Reiniciar gateway/WebUI; `atlas-ai gee project <id>` y `atlas-ai gee verify` con el proyecto real del dueño
   (ya hay credenciales de Earth Engine en `~/.config/earthengine/credentials`).
2. Prueba en vivo: `gee_search`, `gee_composite` (NDVI, zona Pasco/Huanuco), `gee_timeseries`, y el flujo
   «Procesar en GEE» desde la WebUI (incluye el caso sin sesion -> abre Google).
3. Ajustar lo que falle en vivo (el codigo de las llamadas `ee.*` esta probado solo con `ee` simulado).
4. Commit y marcar la fase como HECHA.

## Fase 2 — Colab (diseño provisional)
Colab como ejecutor de trabajos (no túnel a Atlas): Atlas prepara datos → genera notebook parametrizado → el
usuario lo corre en Colab → Atlas trae solo el resultado. Primer entregable: generador de notebooks para
geoestadística (kriging) y ML (Random Forest / clasificación por píxel). Definir con el dueño cuál primero.

## Fase 3 — Supabase
Sin definir. Preguntar al dueño para qué (¿sincronizar el cerebro/memoria? ¿almacenar resultados? ¿auth?).
