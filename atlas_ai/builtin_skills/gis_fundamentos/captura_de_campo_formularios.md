---
name: gis-captura-de-campo-formularios
description: >
  Usar para diseñar la captura de datos geoespaciales en campo con formularios móviles: estructura, lógica condicional,
  validaciones, trabajo sin conexión, sincronización y control de calidad. Activar cuando el usuario mencione: formulario de
  campo, encuesta georreferenciada, captura móvil, XLSForm, ODK, Survey123, Field Maps, QField, Kobo, levantamiento con
  celular, trabajo offline, recolección de datos.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [campo, gis-fundamentos, calidad]
---

# Captura de campo con formularios

## Cuándo usar
- Diseñar un levantamiento de datos con teléfonos o tabletas (inventarios, inspecciones, encuestas).
- Mejorar la calidad de datos de campo con validaciones y listas controladas.
- Para precisión GNSS y puntos de control: `gis-gnss-y-datos-de-campo`; para el modelo de datos: `gis-modelado-de-geodatabases`.

## Antes de empezar
Define: **qué se captura y por qué**, **quién** lo hace (nivel técnico), **dispositivos y conectividad** (¿hay red?), **geometría** (puntos, líneas, polígonos), **exactitud posicional necesaria** (teléfono vs receptor externo),
**idioma** y **flujo posterior** (a qué base va). Si el usuario no tiene claro el contenido, **propón un formulario mínimo** de pocas preguntas esenciales y valida con él.

## Flujo recomendado
1. **Definir variables** y su tipo; eliminar lo que no se usará.
2. **Estructurar el formulario**: secciones cortas, listas desplegables en lugar de texto libre, campos obligatorios solo donde hace falta.
3. **Lógica condicional**: mostrar preguntas según respuestas previas; cálculo automático de campos [F1][F2].
4. **Validaciones**: rangos, formatos, restricciones y mensajes claros.
5. **Georreferencia**: captura automática de posición con registro de exactitud; opción de receptor externo.
6. **Modo sin conexión**: sincronización diferida y manejo de conflictos.
7. **Probar en campo** con un grupo pequeño; ajustar.
8. **Procesar**: control de calidad al subir (duplicados, fuera de área, valores atípicos) (`gis-calidad-y-limpieza-de-datos`).

## Parámetros y criterios
| Elemento | Criterio |
|---|---|
| Formato de definición | XLSForm como estándar abierto para formularios de campo [F1] |
| Plataformas | Compatibles con XLSForm: herramientas de código abierto y comerciales [F1][F2] |
| Posición | Registrar la exactitud reportada del dispositivo con cada captura [F2] |
| Longitud | Cuanto más corto el formulario, mejor la calidad (criterio práctico) |

## Reglas duras
- **No** captures datos personales sin consentimiento y sin justificación.
- **No** uses texto libre donde cabe una lista controlada.
- **No** desplieges sin prueba piloto.
- **Siempre** registra la exactitud posicional con cada punto.
- **Respalda** los datos antes de limpiar el dispositivo.

## Errores frecuentes
- Formularios largos que cansan y bajan la calidad.
- Sin validaciones: valores imposibles y duplicados.
- Dependencia de conexión en zonas sin cobertura.
- Coordenadas con mala exactitud bajo dosel o edificios.

## Validación
- Piloto: tiempo por registro, errores y observaciones de los usuarios.
- Control de calidad automático tras la sincronización.
- Muestras revisadas en campo (verificación independiente).

## Qué reportar al usuario
Formulario (estructura y lógica), plan de sincronización, controles de calidad, instrucciones de uso y archivo para cargar.

## Herramientas
Redacción del formulario en XLSForm y plataformas compatibles [F1][F2]; conversión y carga con `gis-formatos-y-conversion-de-datos`; para observaciones continuas de sensores, el modelo de SensorThings [F3].

## Fuentes
- [F1] XLSForm (vigente). Especificación y guía de formularios en hoja de cálculo. https://xlsform.org/ — verificado: 2026-10-10 — tipo: estandar
- [F2] Open Data Kit (vigente). Documentación: formularios, lógica, captura de ubicación y sincronización. https://docs.getodk.org/ — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] OGC (vigente). OGC SensorThings API: modelo para datos de observación. https://www.ogc.org/standards/sensorthings/ — verificado: 2026-10-10 — tipo: estandar
