# Política de seguridad

## Versiones con soporte

AtlasGeo AI está en desarrollo temprano. Solo recibe correcciones de seguridad la rama `master`; cuando existan versiones etiquetadas, la última publicada.

| Versión | Soporte |
|---|---|
| Última (`master`) | Sí |
| Anteriores | No |

## Cómo reportar una vulnerabilidad

**No abras un issue público** para una vulnerabilidad.

Usa el reporte privado de GitHub: en la pestaña **Security** del repositorio, pulsa **Report a vulnerability**. Así solo lo ve el equipo mantenedor del proyecto.

Si no puedes usar el reporte privado de GitHub, escribe a [@LeoDev2p](https://github.com/LeoDev2p) pidiendo un canal privado, **sin incluir los detalles de la vulnerabilidad** en ese primer mensaje.

Incluye, si puedes:
- Qué componente afecta (gateway, WebUI, un MCP, el sandbox, el instalador…).
- Pasos para reproducirlo y la versión o el commit.
- El impacto que crees que tiene.

## Qué esperar

- Acusamos recibo en unos 7 días, aunque puede tardar más si el equipo está ocupado.
- Te contamos si lo confirmamos como vulnerabilidad y por qué, y cómo lo vamos a tratar.
- Trabajamos contigo en la corrección y, si quieres, te damos el crédito al publicarla.
- Practicamos la divulgación coordinada: te pedimos que esperes a que haya un arreglo antes de hacer público el detalle, para proteger a quienes ya usan AtlasGeo AI. Te mantendremos al tanto del avance y, si el arreglo se demora más de lo razonable, podemos acordar juntos una fecha de divulgación.
- Si investigas y reportas de buena fe, no emprenderemos acciones contra ti.

## Qué cuenta como vulnerabilidad

Sirven de ejemplo estos casos, por la forma en que funciona AtlasGeo AI:

- Escapar del sandbox de scripts (el validador AST y el guard de SQL).
- Leer o escribir fuera de un workspace.
- Acceder a la WebUI desde fuera de `127.0.0.1`, o saltarse su token o la comprobación de `Host`.
- Fugas de credenciales (por ejemplo, `.env` o conexiones PostGIS y Supabase).
- Ejecución de comandos del sistema no prevista por parte de un MCP.

## Riesgos conocidos

AtlasGeo AI deja que un LLM ejecute herramientas y código sobre tu equipo. Estos son los riesgos mínimos que debes asumir al usarlo:

| Riesgo | Qué puede pasar | Cómo reducirlo |
|---|---|---|
| **Código generado por el LLM** | Un script puede hacer más de lo que pediste. El sandbox (validación AST y guard de SQL) reduce el riesgo, pero no es un aislamiento total. | Revisa los scripts antes de aprobarlos y ejecuta con un usuario sin privilegios. |
| **Acceso a archivos** | Un script o un MCP que salga del workspace puede leer o sobrescribir datos. | Trabaja siempre dentro de un workspace y sobre copias de tus datos originales. |
| **Acciones destructivas** | Borrar capas o datasets, `DROP` en PostGIS, o cerrar QGIS o ArcGIS Pro con trabajo sin guardar. | Haz respaldos y guarda tu proyecto antes de lanzar una tarea. |
| **Credenciales** | El `.env`, las conexiones PostGIS y Supabase o el login de Earth Engine pueden acabar en logs, scripts o notas. | No compartas tu carpeta `~/.atlasgeo`, usa cuentas con permisos mínimos y no subas el `.env` al repositorio. |
| **Prompt injection** | Un documento, una nota importada o los metadatos de una capa pueden traer instrucciones que el LLM obedezca. | Importa solo contenido de fuentes confiables y revisa lo que el LLM propone hacer. |
| **WebUI local** | Otro programa del mismo equipo podría intentar usar el panel. Solo escucha en `127.0.0.1` y exige token. | No expongas el puerto a la red ni compartas el token. |
| **Software de terceros** | MCPs externos, skills importadas y dependencias pueden tener sus propias vulnerabilidades. | Instala solo lo que conoces y mantén las dependencias al día. |
| **Resultados automáticos** | Un análisis geoespacial puede salir mal sin avisar (CRS, geometrías inválidas, datos incompletos). | Revisa los resultados antes de usarlos en decisiones reales. |

AtlasGeo AI se ofrece sin garantía (ver [LICENSE](LICENSE)). Por eso conviene revisar lo que se ejecuta y respaldar tus datos.

## Fuera de alcance

- Problemas en software de terceros (QGIS, ArcGIS Pro, ENVI, PostGIS…): repórtalos a sus autores, salvo que AtlasGeo AI los exponga o los empeore.
- Ataques que requieren acceso físico al equipo o que el usuario ya ejecute código malicioso por su cuenta.
