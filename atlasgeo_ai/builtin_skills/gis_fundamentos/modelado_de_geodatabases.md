---
name: gis-modelado-de-geodatabases
description: >
  Usar para diseñar el modelo de datos de una geodatabase o base espacial: entidades, atributos, dominios de valores,
  subtipos, relaciones, claves, reglas de integridad y topología, y normalización. Activar cuando el usuario mencione:
  diseñar base de datos, modelo de datos, esquema, dominios, subtipos, relaciones, claves, integridad, normalización,
  geodatabase, catastro, inventario, estructura de tablas, reglas de validación.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [bases-de-datos, gis-fundamentos, calidad]
---

# Modelado de geodatabases

## Cuándo usar
- Crear una base de datos espacial nueva (inventario, catastro, activos, monitoreo).
- Rediseñar un esquema con duplicidad de datos o sin reglas de calidad.
- Para la implementación y consultas: `gis-postgis-bases-de-datos-espaciales` o `gis-geopackage-spatialite`.

## Antes de empezar
Aclara: **qué entidades** se gestionan y para qué decisiones, **quién edita** (una persona o muchas) y desde dónde (campo, oficina), **volumen**, **vocabularios controlados** existentes, **normas** obligatorias
(esquemas oficiales) y **ciclo de vida** (histórico, versiones). Si el usuario no sabe, **propón un modelo mínimo** con entidades y relaciones y valídalo con él antes de implementar.

## Flujo recomendado
1. **Levantar requisitos**: entidades, atributos, relaciones, reglas de negocio y consultas esperadas.
2. **Modelo conceptual**: entidades y relaciones (uno a uno, uno a muchos, muchos a muchos) [F1].
3. **Modelo lógico**: tablas, claves primarias/foráneas, tipos de dato y nulabilidad; normalizar para evitar duplicidad.
4. **Atributos controlados**: dominios (listas de valores, rangos), subtipos para clases con atributos distintos, y restricciones [F2].
5. **Geometría**: tipo por tabla (punto, línea, polígono), CRS único y precisión; reglas de topología si aplican (`gis-calidad-y-limpieza-de-datos`).
6. **Historial y auditoría**: campos de creación/modificación, usuario y versión.
7. **Implementar** y **probar** con datos de ejemplo y consultas reales; documentar el diccionario de datos (`gis-metadatos-y-linaje`).

## Parámetros y criterios
| Elemento | Criterio |
|---|---|
| Esquema de aplicación | Describir entidades, atributos y relaciones conforme a un modelo de aplicación formal [F1] |
| Integridad | Claves, nulabilidad, restricciones de verificación y dominios en la base [F2] |
| Normalización | Evitar repetir información; un hecho en un solo lugar (criterio práctico) |
| Geometría | Un tipo de geometría y un CRS por tabla [F3] |

## Reglas duras
- **No** diseñes sin conocer las consultas y ediciones previstas.
- **No** mezcles tipos de geometría en una tabla ni CRS en una columna.
- **No** uses texto libre donde corresponde un dominio controlado.
- **Siempre** documenta el diccionario de datos.
- **Pide confirmación** antes de migrar datos existentes.

## Errores frecuentes
- Atributos duplicados en varias tablas.
- Códigos sin tabla de referencia.
- Relaciones muchos a muchos sin tabla intermedia.
- Campos de fecha como texto.
- Sin claves ni índices.

## Validación
- El modelo responde las consultas previstas.
- Restricciones y dominios rechazan datos inválidos en pruebas.
- Un especialista del dominio revisa el diccionario.

## Qué reportar al usuario
Diagrama o lista de entidades y relaciones, diccionario de datos, dominios y reglas, decisiones de diseño y pasos de migración.

## Herramientas
`spatial_db_schema`, `spatial_db_query` y herramientas de base espacial del gateway; creación con SQL espacial (`gis-postgis-bases-de-datos-espaciales`); formatos en `gis-formatos-y-conversion-de-datos`.

## Fuentes
- [F1] ISO (2015). ISO 19109:2015 Geographic information — Rules for application schema. https://www.iso.org/standard/59193.html — verificado: 2026-10-10 — tipo: estandar
- [F2] PostgreSQL (vigente). Restricciones: claves, verificación, no nulos y unicidad. https://www.postgresql.org/docs/current/ddl-constraints.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] OGC (vigente). Simple Feature Access: tipos de geometría y SRID por columna. https://www.ogc.org/standards/sfa/ — verificado: 2026-10-10 — tipo: estandar
