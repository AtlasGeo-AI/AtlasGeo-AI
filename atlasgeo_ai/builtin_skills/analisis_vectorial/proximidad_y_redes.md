---
name: gis-proximidad-y-redes
description: >
  Usar para análisis de proximidad y de redes: distancia al elemento más cercano, vecinos más cercanos, matriz origen-destino,
  ruta más corta o más rápida, áreas de servicio e isócronas, accesibilidad a servicios. Activar cuando el usuario mencione:
  más cercano, distancia a, ruta, ruteo, área de servicio, isócrona, tiempo de viaje, accesibilidad, cobertura de un servicio,
  red vial, ubicación óptima, desplazamiento.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [analisis-vectorial, redes, urbano]
---

# Proximidad y análisis de redes

## Cuándo usar
- Medir distancia o tiempo hasta servicios (hospitales, escuelas, agua, emergencias).
- Calcular rutas, áreas de servicio, matrices origen-destino, cobertura poblacional.
- Para solo "zona a X metros en línea recta" basta un buffer (`gis-geoprocesamiento-vectorial`).
- Para flotas con varios vehículos, ubicación de instalaciones o redes de servicios: `gis-logistica-ubicacion-asignacion`.

## Antes de empezar
Define: **orígenes y destinos**, **modo de viaje** (a pie, bicicleta, vehículo), **medida de coste** (distancia o tiempo), **fuente de la red** (red vial oficial, OpenStreetMap, red propia) y su
**fecha**, y si hay **restricciones** (sentidos únicos, giros prohibidos, peajes, cierres). Si el usuario no tiene red, propón OpenStreetMap y **cita la atribución y la licencia** [F2].
Si pide "tiempo" y no hay velocidades en los datos, **pregunta o declara** las velocidades asumidas.

## Flujo recomendado
1. **Elegir el tipo de distancia**: en línea recta (euclidiana) si no hay red o es un cribado previo; a lo largo de la red si el desplazamiento está canalizado [F1].
2. **Preparar la red**: líneas conectadas en los nodos (topología), sentido de circulación, coste por tramo (longitud o longitud ÷ velocidad), restricciones.
3. **Ajustar orígenes/destinos a la red** (snapping) con una tolerancia explícita en metros y registrar los que no se ajustan.
4. **Ejecutar**: vecino más cercano (k vecinos), ruta más corta, matriz O-D o área de servicio con corte de coste (p. ej. 5, 10, 15 min) [F1].
5. **Verificar conectividad**: componentes aislados dan "sin ruta"; no los interpretes como "muy lejos".
6. **Resumir**: por destino/origen, por zona, población dentro del área de servicio (con reparto proporcional, ver `gis-geoprocesamiento-vectorial`).
7. **Contrastar** con un recorrido conocido o con una consulta de otro proveedor para una pareja O-D.

## Parámetros y criterios
| Decisión | Criterio |
|---|---|
| Euclidiana vs red | Usa red cuando hay barreras (ríos, montañas, autopistas) o cuando importa el tiempo; la euclidiana subestima el recorrido real [F1] |
| Algoritmo de ruta | El camino más corto con costes no negativos se resuelve con Dijkstra [F3] |
| Coste | Tiempo para accesibilidad a servicios; distancia para costes logísticos (criterio práctico) |
| Tolerancia de snapping | Unos pocos a decenas de metros según el origen del dato; documéntala (criterio práctico) |

Las áreas de servicio son **polígonos de alcance por coste**, no círculos; si el usuario pide "radio de cobertura", aclara cuál quiere.

## Reglas duras
- **No mezcles** costes de distinta unidad (metros y minutos) en una misma red sin conversión explícita.
- **No presentes** isócronas sin indicar modo, velocidades y fecha de la red.
- **No uses** datos de ruteo de un servicio externo sin comprobar su licencia y sus límites de uso.
- Si hay orígenes sin ruta, **repórtalos**; no los descartes en silencio.

## Errores frecuentes
- Red desconectada por cruces sin nodo (puentes/pasos a nivel mal modelados).
- Sentidos únicos ignorados.
- Velocidad única en toda la red (subestima tiempos en zona urbana).
- Contar población en el área de servicio con polígonos de manzana enteros que solo se tocan parcialmente.
- Usar distancia en grados (EPSG:4326) en el cálculo.

## Validación
- Una o dos rutas verificadas manualmente (longitud y recorrido razonables).
- Todos los orígenes y destinos ajustados o listados como no ajustados.
- Las isócronas son monótonas (la de 10 min contiene a la de 5 min).
- Resultado en CRS declarado y unidades claras.

## Qué reportar al usuario
Red usada (fuente y fecha), modo y velocidades, tolerancias, resultados (tabla O-D, áreas de servicio, población cubierta), orígenes sin ruta y limitaciones.

## Herramientas
Para redes viales en bases de datos espaciales, extensiones de ruteo sobre PostGIS [F4]; para descarga de red abierta, consultas a OpenStreetMap; localiza lo disponible con `find_tool_for_task`.

## Fuentes
- [F1] Boeing, G. (2017). OSMnx: New methods for acquiring, constructing, analyzing, and visualizing complex street networks. Computers, Environment and Urban Systems 65:126–139. https://doi.org/10.1016/j.compenvurbsys.2017.05.004 — verificado: 2026-10-10 — tipo: paper
- [F2] OpenStreetMap Foundation (vigente). Copyright y licencia (ODbL) y atribución. https://www.openstreetmap.org/copyright — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] Dijkstra, E. W. (1959). A note on two problems in connexion with graphs. Numerische Mathematik 1:269–271. https://doi.org/10.1007/BF01386390 — verificado: 2026-10-10 — tipo: paper
- [F4] pgRouting (vigente). Documentación de ruteo sobre PostGIS. https://pgrouting.org/documentation.html — verificado: 2026-10-10 — tipo: doc-oficial
