---
name: lidar-inventario-biomasa-forestal
description: >
  Usar para estimar variables forestales con LiDAR: altura de dosel, métricas de la nube, biomasa aérea y carbono, delineación
  de copas, y su calibración con parcelas de campo y ecuaciones alométricas. Activar cuando el usuario mencione: biomasa,
  carbono forestal, inventario forestal, altura de árboles, métricas LiDAR, copas individuales, volumen de madera, parcelas,
  modelo de biomasa, alometría.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [lidar, forestal, ml-espacial]
---

# LiDAR: inventario forestal y biomasa

## Cuándo usar
- Convertir una nube LiDAR clasificada en variables forestales (altura, cobertura, biomasa).
- Calibrar un modelo con parcelas de campo y aplicarlo a toda el área.
- Antes: suelo bien clasificado y CHM (`lidar-filtrado-suelo-calidad`, `lidar-terreno-dosel`).

## Antes de empezar
Necesitas: **nube normalizada por altura** (alturas sobre el suelo) y su densidad, **parcelas de campo** georreferenciadas (tamaño, fecha, mediciones de DAP y altura, especie/densidad de madera), **ecuación alométrica**
adecuada al bioma (o declarar que no existe) y **fecha** (compatible con el LiDAR). Sin parcelas de campo **no hay biomasa calibrada**: solo altura y estructura. Si el usuario no tiene alometría, **propón** una ecuación
publicada para el bioma y **marca la incertidumbre** [F3].

## Flujo recomendado
1. **Normalizar** alturas (altura sobre el suelo) y filtrar ruido.
2. **Calcular métricas** por celda o parcela: altura media/percentiles, cobertura, variabilidad, densidad de retornos [F1].
3. **Calcular biomasa de campo** por parcela con alometría y densidad de madera [F3].
4. **Ajustar el modelo** entre métricas LiDAR y biomasa de campo (regresión o aprendizaje automático) con validación espacial (`ml-espacial-regresion-prediccion`) [F2].
5. **Aplicar** a toda el área con resolución consistente con el tamaño de parcela.
6. **Delinear copas** (opcional) con máximos locales del CHM y reportar limitaciones en bosque denso [F4].
7. **Estimar incertidumbre** y reportar RMSE relativo.
8. **Convertir** a carbono con el factor aplicable y declarar su fuente.

## Parámetros y criterios
| Elemento | Criterio |
|---|---|
| Métricas LiDAR | Percentiles de altura, cobertura de dosel, medidas de variabilidad [F1] |
| Modelos | Relaciones entre métricas y biomasa; los resultados varían por bioma y densidad de pulso [F2] |
| Alometría | Ecuaciones por bioma/región; la densidad de madera es una entrada clave [F3] |
| Resolución del mapa | Igual o mayor que el tamaño de la parcela de calibración (criterio práctico) |
| Carbono | Fracción de carbono aplicada a la biomasa; declarar el valor y su fuente |

## Reglas duras
- **Nunca** reportes biomasa sin parcelas de campo ni incertidumbre.
- **Nunca** apliques un modelo de un bioma a otro sin evaluarlo.
- **No** uses resoluciones más finas que la parcela de calibración.
- **Siempre** valida con parcelas no usadas en el ajuste.
- **Declara** fechas de LiDAR y de campo (cambio entre ambas).

## Errores frecuentes
- Parcelas con error de ubicación respecto al píxel (GNSS pobre bajo dosel).
- Calibrar y validar con las mismas parcelas.
- Mezclar sensores/densidades sin considerar su efecto en las métricas.
- Árboles pequeños y sotobosque subestimados.

## Validación
- RMSE y sesgo en parcelas independientes (validación espacial).
- Gráfico observado vs predicho sin tendencia.
- Coherencia con inventarios oficiales de la región.

## Qué reportar al usuario
Parcelas y alometría, métricas, modelo y métricas de error, mapa de biomasa/carbono con incertidumbre, limitaciones y fechas.

## Herramientas
AtlasGeo (LiDAR): `canopy_height_model`, `point_density`, `classify_ground`, `generate_dem`; modelado en scripts validados (`validate_script`) o con `ml-espacial-regresion-prediccion`; GNSS de parcelas en `gis-gnss-y-datos-de-campo`.

## Fuentes
- [F1] Lefsky, M. A., Cohen, W. B., Parker, G. G. y Harding, D. J. (2002). Lidar remote sensing for ecosystem studies. BioScience 52(1):19–30. https://doi.org/10.1641/0006-3568(2002)052[0019:LRSFES]2.0.CO;2 — verificado: 2026-10-10 — tipo: paper
- [F2] Zolkos, S. G., Goetz, S. J. y Dubayah, R. (2013). A meta-analysis of terrestrial aboveground biomass estimation using lidar remote sensing. Remote Sensing of Environment 128:289–298. https://doi.org/10.1016/j.rse.2012.10.017 — verificado: 2026-10-10 — tipo: paper
- [F3] Chave, J. et al. (2014). Improved allometric models to estimate the aboveground biomass of tropical trees. Global Change Biology 20(10):3177–3190. https://doi.org/10.1111/gcb.12629 — verificado: 2026-10-10 — tipo: paper
- [F4] Roussel, J.-R. et al. (2020). lidR: An R package for analysis of Airborne Laser Scanning (ALS) data. Remote Sensing of Environment 251:112061. https://doi.org/10.1016/j.rse.2020.112061 — verificado: 2026-10-10 — tipo: paper
