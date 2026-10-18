# Plantilla maestra de skills (formato "instrucción para el LLM")

> Copia este archivo, renómbralo (p. ej. `interpolacion_espacial.md`) y rellena cada sección. Valida con
> `atlasgeo skill validate`; las que pasan se suben al cerebro con `atlasgeo skill sync-brain`.

## Principios

1. **Una skill es una instrucción para el LLM, no un artículo.** Cada sección responde a: *qué debo comprobar, qué debo
   preguntar, qué debo hacer y en qué orden, qué NO debo hacer, qué debo entregar*.
2. **Global, no regional.** Una skill no debe asumir un país. Si hay datos regionales (CRS oficiales, normas), preséntalos como
   **ejemplos** y manda al LLM a confirmar con el usuario.
3. **Neutral respecto al software.** Describe el método y los criterios; el LLM localiza la herramienta con `find_tool_for_task`.
   No ates la skill a un programa (el validador lo avisa). La decisión de *qué software usar y cuándo* vive en
   `gis-seleccion-de-software-y-motor` (única con `menciona_software: true`). Las herramientas propias de AtlasGeo sí pueden citarse en `## Herramientas`.
4. **Nada inventado.** Cada cifra de `## Parámetros y criterios` lleva `[F#]` o la marca `(criterio práctico)`. Cada fuente lleva URL,
   `verificado: AAAA-MM-DD` y `tipo:`.
5. **Pregunta antes de suponer.** Define en `## Antes de empezar` qué datos son obligatorios y qué hacer si el usuario no los conoce.

## Frontmatter (obligatorio)

```yaml
---
name: dominio-tema-especifico            # único, con guiones
description: >
  Usar para <qué resuelve>. Activar cuando el usuario mencione: <palabras clave y sinónimos>.
version: 2.0
actualizado: AAAA-MM-DD
revisar_antes: AAAA-MM-DD                 # posterior a 'actualizado' (≈ 6 meses)
confianza: alta | media | baja
areas: [dominio, subdominio]
---
```

## Secciones (en este orden)

| Sección | Contenido |
|---|---|
| `## Cuándo usar` | Disparadores y límites ("no usar si… → ir a la skill X") |
| `## Antes de empezar` | Datos que el LLM **debe** tener; qué preguntar; qué hacer si el usuario no sabe |
| `## Flujo recomendado` | Pasos numerados, en imperativo, con puntos de decisión |
| `## Parámetros y criterios` | Tablas con valores, umbrales y fórmulas, **cada uno con `[F#]`** o `(criterio práctico)` |
| `## Reglas duras` | "Nunca…", "Siempre…": lo que no se negocia |
| `## Errores frecuentes` | Síntoma → causa |
| `## Validación` | Comprobaciones objetivas antes de entregar |
| `## Qué reportar al usuario` | Contenido mínimo del informe en lenguaje del usuario |
| `## Herramientas` | Herramientas de AtlasGeo y cómo localizar otras (sin nombrar programas de escritorio) |
| `## Fuentes` | `- [F1] Autor (año). Título. https://… — verificado: AAAA-MM-DD — tipo: estandar\|paper\|doc-oficial\|libro\|guia` |

Mínimo 3 fuentes, al menos una de tipo `estandar`, `paper`, `doc-oficial` o `libro`.

## Lista de comprobación antes de proponer una skill

- [ ] ¿Funciona igual para un usuario de cualquier país?
- [ ] ¿Cada número tiene fuente o está marcado como criterio práctico?
- [ ] ¿Las URL y DOI abren y corresponden a lo que se cita?
- [ ] ¿Dice qué preguntar cuando falta información?
- [ ] ¿Dice qué NO hacer?
- [ ] ¿Pasa `atlasgeo skill validate` sin errores ni avisos?
