```

███████╗██╗  ██╗██╗██╗     ██╗     ███████╗    ██████╗ ██╗███████╗
██╔════╝██║ ██╔╝██║██║     ██║     ██╔════╝   ██╔════╝ ██║██╔════╝
███████╗█████╔╝ ██║██║     ██║     ███████╗   ██║  ███╗██║███████╗
╚════██║██╔═██╗ ██║██║     ██║     ╚════██║   ██║   ██║██║╚════██║
███████║██║  ██╗██║███████╗███████╗███████║   ╚██████╔╝██║███████║
╚══════╝╚═╝  ╚═╝╚═╝╚══════╝╚══════╝╚══════╝    ╚═════╝ ╚═╝╚══════╝

```

# Skills GIS de AtlasGeo

Conocimiento geoespacial **para que el LLM no invente**. Cada skill es una instrucción verificable: qué comprobar, qué preguntar
al usuario, qué hacer paso a paso, qué no hacer y qué entregar. Son **globales** (válidas para cualquier país) y **neutrales
respecto al software**: describen el método; la decisión de *qué programa usar y cuándo* vive en `gis-seleccion-de-software-y-motor`.

- Cada cifra lleva su fuente (`[F#]`) o la marca `(criterio práctico)`; cada fuente, URL y fecha de verificación.
- `atlasgeo skill validate` las comprueba; `atlasgeo skill sync-brain` sube al cerebro las que pasan.
- Punto de entrada: [`gis-metodo-de-trabajo-geoespacial`](gis_fundamentos/metodo_de_trabajo_geoespacial.md) (enruta cualquier tarea).

Plantilla y principios: [skills.md](skills.md) · Cómo contribuir: [CONTRIBUTING.md](CONTRIBUTING.md)

---

## Catálogo (66 skills)

### Fundamentos y datos — `gis_fundamentos/`
- [gis-metodo-de-trabajo-geoespacial](gis_fundamentos/metodo_de_trabajo_geoespacial.md) — enrutador: de la petición a la skill correcta
- [gis-crs-datums-proyecciones](gis_fundamentos/crs_datums_proyecciones.md) — CRS, datums y proyecciones (cualquier país)
- [gis-formatos-y-conversion-de-datos](gis_fundamentos/formatos_y_conversion_de_datos.md) — Shapefile, GeoPackage, COG, Parquet, NetCDF
- [gis-calidad-y-limpieza-de-datos](gis_fundamentos/calidad_y_limpieza_de_datos.md) — geometrías, topología, atributos
- [gis-georreferenciacion](gis_fundamentos/georreferenciacion.md) — puntos de control y transformaciones
- [gis-gnss-y-datos-de-campo](gis_fundamentos/gnss_y_datos_de_campo.md) — GNSS, RTK/PPK, alturas
- [gis-datos-climaticos-netcdf](gis_fundamentos/datos_climaticos_netcdf.md) — rejillas climáticas, anomalías
- [gis-metadatos-y-linaje](gis_fundamentos/metadatos_y_linaje.md) — metadatos y procedencia
- [gis-postgis-bases-de-datos-espaciales](gis_fundamentos/postgis_bases_de_datos_espaciales.md) — PostGIS
- [gis-geopackage-spatialite](gis_fundamentos/geopackage_spatialite.md) — bases espaciales en archivo
- [gis-scripts-geoespaciales-seguros](gis_fundamentos/scripts_geoespaciales_seguros.md) — cuando hay que programar
- [gis-automatizacion-flujos](gis_fundamentos/automatizacion_de_flujos.md) — flujos repetibles y por lotes
- [gis-destilado-de-documentos](gis_fundamentos/destilado_de_documentos.md) — extraer lo relevante de documentos al cerebro
- [gis-seleccion-de-software-y-motor](gis_fundamentos/seleccion_de_software_y_motor.md) — qué programa usar y cuándo (única skill que nombra software)
- [gis-modelado-de-geodatabases](gis_fundamentos/modelado_de_geodatabases.md) — esquemas, dominios, integridad
- [gis-captura-de-campo-formularios](gis_fundamentos/captura_de_campo_formularios.md) — formularios móviles
- [gis-tiempo-real-iot-geocercas](gis_fundamentos/tiempo_real_iot_geocercas.md) — sensores, alertas, tableros
- [gis-nlp-espacial-toponimos](gis_fundamentos/nlp_espacial_toponimos.md) — de textos a mapas

### Análisis vectorial y de decisión — `analisis_vectorial/`
- [gis-geoprocesamiento-vectorial](analisis_vectorial/geoprocesamiento_vectorial.md) · [gis-proximidad-y-redes](analisis_vectorial/proximidad_y_redes.md) · [gis-geocodificacion](analisis_vectorial/geocodificacion.md)
- [gis-interpolacion-espacial](analisis_vectorial/interpolacion_espacial.md) · [gis-estadistica-espacial](analisis_vectorial/estadistica_espacial.md) · [gis-muestreo-espacial](analisis_vectorial/muestreo_espacial.md)
- [gis-analisis-multicriterio](analisis_vectorial/analisis_multicriterio.md) · [gis-logistica-ubicacion-asignacion](analisis_vectorial/logistica_y_ubicacion_asignacion.md)

### GIS 3D y gemelos digitales — `gis_3d/`
- [gis-gemelos-digitales](gis_3d/modelado_3d_y_gemelos_digitales.md) — modelos urbanos, sombras, BIM-GIS

### Raster — `raster/`
- [raster-algebra-reclasificacion-zonales](raster/algebra_reclasificacion_zonales.md) · [raster-mosaico-recorte-remuestreo](raster/mosaico_recorte_remuestreo.md)

### Cartografía — `cartografia/`
- [cartografia-diseno-de-mapas](cartografia/diseno_de_mapas.md) · [cartografia-publicacion-servicios-ogc](cartografia/publicacion_servicios_ogc.md)

### Teledetección — `Spectral_analysis/`
- [teledeteccion-seleccion-y-descarga](Spectral_analysis/seleccion_y_descarga_de_imagenes.md) — sensores, catálogos STAC
- [teledeteccion-optica-preproceso-indices](Spectral_analysis/optica_preproceso_e_indices.md) — reflectancia, máscaras, índices
- [teledeteccion-correccion-atmosferica-topografica](Spectral_analysis/correccion_atmosferica_topografica.md) — Landsat/Sentinel y otros sensores
- [teledeteccion-envi-correccion-atmosferica](Spectral_analysis/envi_correccion_atmosferica_landsat.md) — qué existe en ENVI y Landsat 9
- [teledeteccion-analisis-espectral](Spectral_analysis/analisis_espectral.md) — firmas, PCA, desmezcla
- [teledeteccion-fusion-y-mosaicos](Spectral_analysis/fusion_y_mosaicos.md) — pansharpening y compuestos
- [teledeteccion-series-temporales-cambios](Spectral_analysis/series_temporales_y_cambios.md) — cambios y tendencias
- [teledeteccion-vegetacion](Spectral_analysis/vegetacion_indices_y_salud.md) · [teledeteccion-agua](Spectral_analysis/agua_superficial.md) · [teledeteccion-severidad-incendios](Spectral_analysis/severidad_incendios.md) · [teledeteccion-temperatura-superficial](Spectral_analysis/temperatura_superficial.md)
- [teledeteccion-suelo-y-urbano](Spectral_analysis/suelo_y_urbano_indices.md) · [teledeteccion-ortorrectificacion-corregistro](Spectral_analysis/ortorrectificacion_y_corregistro.md)
- [sar-sentinel1-preproceso-inundaciones](Spectral_analysis/sar_sentinel1_preproceso_e_inundaciones.md) — radar
- [teledeteccion-insar-subsidencia](Spectral_analysis/insar_subsidencia.md) · [teledeteccion-gases-atmosfericos](Spectral_analysis/gases_atmosfericos.md)

### Clasificación y aprendizaje automático — `spatial_machine_learning/`
- [ml-espacial-clasificacion-exactitud](spatial_machine_learning/clasificacion_supervisada_y_exactitud.md) — supervisada y exactitud
- [ml-espacial-clasificacion-no-supervisada](spatial_machine_learning/clasificacion_no_supervisada.md)
- [ml-espacial-segmentacion-obia](spatial_machine_learning/segmentacion_y_obia.md)
- [ml-espacial-regresion-prediccion](spatial_machine_learning/regresion_y_prediccion_espacial.md) · [ml-espacial-aprendizaje-profundo](spatial_machine_learning/aprendizaje_profundo_geoespacial.md)

### Terreno, hidrología y riesgos
- [terreno-caracterizacion-superficie](geomorphology_terrain/caracterizacion_de_superficie.md) · [terreno-visibilidad-perfiles](geomorphology_terrain/visibilidad_y_perfiles.md) · [terreno-volumenes-diferencias-mdt](geomorphology_terrain/volumenes_y_diferencias_de_mdt.md)
- [hidrologia-dem-acondicionamiento-cuencas](scientific_hydrology/hidrologia_dem_acondicionamiento_y_cuencas.md) · [hidrologia-morfometria-cuencas](scientific_hydrology/morfometria_de_cuencas.md)
- [riesgos-susceptibilidad-amenazas](riesgos_y_amenazas/susceptibilidad_a_amenazas.md)

### LiDAR y fotogrametría
- [lidar-filtrado-suelo-calidad](lidar_pointclouds/lidar_filtrado_suelo_y_calidad.md) · [lidar-terreno-dosel](lidar_pointclouds/lidar_terreno_y_dosel.md) · [lidar-clasificacion-ml](lidar_pointclouds/lidar_clasificacion_ml.md) · [lidar-inventario-biomasa-forestal](lidar_pointclouds/lidar_biomasa_forestal.md)
- [fotogrametria-drones-planificacion-calidad](photogrammetry/fotogrametria_drones_planificacion_y_calidad.md) · [fotogrametria-procesamiento](photogrammetry/fotogrametria_procesamiento.md)

### Aplicaciones (orquestan las anteriores) — `aplicaciones/`
- [aplicaciones-cobertura-y-deforestacion](aplicaciones/cobertura_del_suelo_y_deforestacion.md) · [aplicaciones-agricultura-cultivos](aplicaciones/agricultura_y_cultivos.md)

---

## Estructura de cada skill

`Cuándo usar` → `Antes de empezar` → `Flujo recomendado` → `Parámetros y criterios` → `Reglas duras` → `Errores frecuentes`
→ `Validación` → `Qué reportar al usuario` → `Herramientas` → `Fuentes`.

## Licencia

MIT License — ver [LICENCE](LICENCE).

Copyright (c) 2026 LeoDev2p and AtlasGeo AI contributors
