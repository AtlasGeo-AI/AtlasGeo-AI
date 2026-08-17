# resumen_sig

> SIG, GIS, geoinformación, educativo, referencia

## ¿Qué son los Sistemas de Información Geográfica (SIG/GIS)?

**Definición**: Un SIG (GIS en inglés, Geographic Information System) es un sistema informático que captura, almacena, analiza, gestiona y visualiza datos geográficos o espaciales — es decir, información que tiene una componente de localización (coordenadas).

**Componentes clave**:
1. **Hardware**: equipos donde corre el sistema.
2. **Software**: herramientas como QGIS, ArcGIS, Google Earth, etc.
3. **Datos**: la base de un SIG. Se dividen en dos modelos principales:
   - **Vectorial**: puntos, líneas y polígonos (ej. ubicación de una ciudad, un río, un lote). Cada entidad lleva atributos (tabla de datos asociada).
   - **Raster**: celdas o píxeles en una cuadrícula (ej. imágenes satelitales, modelos de elevación, NDVI).
4. **Personas**: analistas, técnicos y usuarios.
5. **Métodos**: procedimientos y modelos de análisis.

**Funcionalidades principales**:
- **Captura y edición**: digitalización, GPS, teledetección.
- **Almacenamiento**: bases de datos espaciales (PostGIS, SpatiaLite, GeoPackage).
- **Análisis espacial**: buffers, superposición (overlay), intersecciones, cálculo de áreas/volúmenes, análisis de redes, interpolación.
- **Visualización**: mapas temáticos, cartografía, tableros.
- **Publicación**: mapas web (GeoServer, MapServer, Leaflet).

**Sistema de referencia**: los datos usan un **CRS (Coordinate Reference System)** o EPSG (ej. EPSG:4326 WGS84, EPSG:32718 UTM). CRS correctos son críticos para análisis correctos.

**Casos de uso**: planificación urbana, gestión de catastro, agricultura de precisión, gestión de riesgos y desastres, medio ambiente, logística, estudios de mercado, salud pública.

**En el contexto de Atlas**: los SIG se integran vía MCPs geoespaciales (QGIS, SpatiaLite, PostGIS) para consultar y procesar capas vectoriales/raster y bases de datos espaciales.
