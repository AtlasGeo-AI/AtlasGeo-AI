---
name: gis-calidad-y-limpieza-de-datos
description: >
  Usar para evaluar y corregir la calidad de datos vectoriales y tabulares antes de analizarlos: geometrías inválidas, duplicados,
  topología (huecos, solapes, autointersecciones), atributos nulos o inconsistentes, valores atípicos y CRS. Activar cuando el
  usuario mencione: geometría inválida, error de topología, limpiar capa, duplicados, huecos entre polígonos, solapes, autointersección,
  datos sucios, control de calidad, "la herramienta falla en esta capa".
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: alta
areas: [gis-fundamentos, calidad]
---

# Calidad y limpieza de datos vectoriales

## Cuándo usar
- **Antes** de cualquier overlay, unión, disolución, análisis de red o carga a base de datos.
- Cuando un geoproceso falla con errores de "geometría inválida" o produce resultados extraños.
- Al recibir datos de terceros o de campo.

## Antes de empezar
Necesitas saber: **tipo de geometría esperado**, **reglas de negocio** (¿los polígonos pueden solaparse? ¿qué campos son obligatorios? ¿qué dominios de valores?) y el
**CRS**. Si el usuario no tiene reglas, propón las genéricas de la tabla y pídele confirmación.

## Flujo recomendado
1. **Perfilar la capa**: número de entidades, tipos de geometría, entidades vacías o nulas, CRS, extensión, campos (tipo, % de nulos, valores únicos).
2. **Validar geometrías** con las reglas de OGC Simple Features: anillos cerrados, sin autointersecciones, polígonos con al menos tres vértices distintos [F1]. Lista las inválidas **con su motivo**.
3. **Reparar** solo lo inválido con una función de reparación y revisa el cambio de área; si es significativo, inspecciona a mano [F2].
4. **Eliminar o fusionar duplicados** (geometría y atributos idénticos) después de decidir el criterio (¿mismo ID? ¿misma geometría?).
5. **Revisar topología** según el tipo: polígonos (huecos, solapes), líneas (colgantes, no conectadas), puntos (duplicados cercanos). Aplica una tolerancia explícita en unidades del CRS.
6. **Normalizar atributos**: tipos correctos, mayúsculas/minúsculas, espacios, formatos de fecha, dominios válidos; marca los atípicos, no los borres sin acuerdo.
7. **Guardar** la capa limpia en una salida nueva junto con un registro de cambios (qué entidades se tocaron y por qué).

## Parámetros y criterios
| Problema | Detección | Corrección habitual |
|---|---|---|
| Autointersección (lazo, "bowtie") | Validación de geometría [F1] | Reparar con función de reconstrucción de geometría (`ST_MakeValid` u equivalente) [F2] |
| Anillo no cerrado, menos de 3 vértices | Validación [F1] | Reparar o descartar y registrar |
| Duplicados exactos | Agrupar por geometría (+ campos clave) | Conservar uno; sumar o combinar atributos según regla |
| Huecos / solapes entre polígonos vecinos | Regla de topología | Ajustar con tolerancia pequeña (criterio práctico: unas pocas veces la precisión posicional del dato) |
| Vértices casi coincidentes | Distancia entre vértices | Ajustar (snap) con tolerancia explícita (criterio práctico) |
| Nulos o vacíos en campos obligatorios | Perfil de atributos | Pedir dato o marcar; no inventar |
| Valores fuera de dominio / atípicos | Rango, lista de valores, percentiles | Marcar para revisión |
| CRS ausente o incoherente | Metadato vs rango de coordenadas | Ver `gis-crs-datums-proyecciones` |

## Reglas duras
- **Nunca "repares" en el original**; trabaja sobre una copia.
- **No borres** entidades sin registrar cuáles y por qué.
- **No inventes valores** para rellenar nulos; si hay que imputar, explica el método y márcalo.
- Una tolerancia sin unidades es un error: expresa siempre la tolerancia en unidades del CRS (metros en proyectado).
- No uses un buffer de distancia cero como único método de reparación si no verificaste que conserva la forma; comprueba el área antes y después.

## Errores frecuentes
- Reparar geometrías y no verificar que el área cambió de forma notable.
- Usar una tolerancia en grados sobre una capa geográfica (el equivalente en metros varía con la latitud).
- Eliminar duplicados que en realidad son entidades distintas con la misma geometría (p. ej. varias parcelas apiladas).
- Dejar entidades nulas o multipartes sin querer al disolver.
- No revisar el tipo de geometría tras reparar (un polígono puede convertirse en colección o en línea).

## Validación
- Cero geometrías inválidas y cero vacías en la salida.
- Conteo antes/después con la explicación de cada diferencia.
- Suma de áreas dentro de una tolerancia razonable, o diferencia explicada.
- Los atributos obligatorios están completos o los nulos están listados.
- Se informan las medidas de calidad de datos (exhaustividad, consistencia lógica, exactitud posicional y temática) [F3].

## Qué reportar al usuario
Tabla de hallazgos (tipo, cantidad, acción tomada), cuántas entidades quedaron, cuánto cambió el área total, y lista de lo que requiere decisión del usuario.

## Herramientas
Validación y reparación de geometrías con las herramientas nativas del geoproceso o con SQL espacial en la base de datos (ver `gis-postgis-bases-de-datos-espaciales`); localízalas con
`find_tool_for_task`. Si programas, usa `validate_script`.

## Fuentes
- [F1] OGC (vigente). Simple Feature Access: definición de geometrías válidas y operaciones. https://www.ogc.org/standards/sfa/ — verificado: 2026-10-10 — tipo: estandar
- [F2] PostGIS (vigente). ST_MakeValid: reparación de geometrías inválidas. https://postgis.net/docs/ST_MakeValid.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] ISO (2013). ISO 19157 Data quality: exhaustividad, consistencia lógica, exactitud posicional y temática. https://www.iso.org/standard/32575.html — verificado: 2026-10-10 — tipo: estandar
