# Contribuir a las skills de AtlasGeo

Gracias por querer mejorar las skills. Una skill es una **instrucción verificable** para el LLM: le dice qué comprobar, qué
preguntar, qué hacer, qué no hacer y qué entregar. Lee primero [skills.md](skills.md) (plantilla y principios).

## Cómo proponer una skill

1. Copia `skills.md`, ponle un nombre descriptivo y colócala en la carpeta del dominio (`gis_fundamentos/`, `analisis_vectorial/`,
   `raster/`, `Spectral_analysis/`, `spatial_machine_learning/`, `geomorphology_terrain/`, `scientific_hydrology/`,
   `lidar_pointclouds/`, `photogrammetry/`, `cartografia/`, `riesgos_y_amenazas/`, `aplicaciones/`).
2. Completa **todas** las secciones en el orden de la plantilla.
3. Verifica cada fuente (la URL abre y dice lo que citas; el DOI resuelve a ese artículo).
4. Ejecuta `atlasgeo skill validate`: debe quedar sin errores ni avisos.
5. Abre un pull request con: qué problema resuelve, qué fuentes usa y qué probaste.

## Estándares de calidad

- **Global**: no asumas un país. Los datos regionales van como ejemplos y con la indicación de confirmar con el usuario.
- **Neutral respecto al software**: describe método y criterios; el LLM busca la herramienta con `find_tool_for_task`. Qué programa usar y cuándo se decide en `gis-seleccion-de-software-y-motor`.
- **Sin cifras sin respaldo**: `[F#]` o `(criterio práctico)`; nunca una cifra "de memoria".
- **Sin ambigüedad**: pasos numerados, decisiones explícitas, umbrales con unidad.
- **Honesta**: di qué no cubre y cuándo derivar a otra skill.

## Reportar errores o fuentes caídas

Abre un issue con el nombre de la skill, la cita afectada y la corrección propuesta (con la fuente que la respalda).

## Código de conducta

Respeto y rigor técnico. Las críticas se dirigen al contenido, no a las personas.
