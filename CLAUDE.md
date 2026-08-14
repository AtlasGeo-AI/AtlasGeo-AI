# Adaptador de Reglas
Lee y aplica de manera estricta todas las instrucciones, limites y protocolos definidos en el archivo maestro de este proyecto:

@AGENTS.md

# Instrucciones para Claude (Monorepo GIS)

## Contexto de Memoria
- Tienes acceso a un cerebro de notas en `obsidian/`.
- Al finalizar tareas complejas de geoprocesamiento o correccion de bugs, debes documentar el aprendizaje en `obsidian/AtlasAI/Memoria/errores_frecuentes.md` de forma autonoma.

## Practicas GIS Requeridas
- Valida la integridad de las geometrias (`is_valid`) antes de ejecutar operaciones espaciales pesadas de interseccion o union.
- Si requieres realizar calculos metricos (distancias, areas), transforma las capas geograficas (EPSG:4326) a un sistema proyectado local (UTM) correspondiente.
