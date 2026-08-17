# init_paso5_spatialite

> spatialite, init, instalacion, mod_spatialite, py7zr

El binario oficial de Gaia-SINS para Windows es .7z (mod_spatialite-5.1.0-win-amd64.7z), NO .zip. Se extrae con py7zr (dependencia añadida). La ruta del dll se guarda en atlas_config.json -> mod_spatialite y spatial._ext_path() la resuelve (env MOD_SPATIALITE > config > OSGeo4W) para el load_extension transparente. El paquete trae todas las DLLs dependientes junto al dll.
