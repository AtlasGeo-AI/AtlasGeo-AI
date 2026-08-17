# init_paso6_postgis

> postgis, init, postgresql, extension, activacion

En el Paso 6/7 del init: se detecta PostgreSQL con _detect_postgres() (psql en PATH o rutas comunes C:\Program Files\PostgreSQL\*\bin\psql.exe y C:/PostgreSQL). Si hay instalación, se piden credenciales y se ejecuta la activación con autocommit (asyncpg ejecuta fuera de transacción por defecto): CREATE EXTENSION IF NOT EXISTS postgis; CREATE EXTENSION IF NOT EXISTS postgis_topology; y se registra la conexión como 'postgis_local' en atlas_config.json (postgis_conns). Si no hay PostgreSQL, mensaje breve de instalarlo. En el equipo de Cesar hay PostgreSQL 17 instalado (C:\Program Files\PostgreSQL\17\bin\psql.exe) pero el servicio postgresql* estaba detenido.
