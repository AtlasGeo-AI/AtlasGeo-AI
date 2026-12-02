// AtlasGeo-AI: mascara de nubes por sensor (lo mantiene AtlasGeo; no lo edites aqui).
// Uso: var nubes = require('users/<usuario>/<repo>:preproceso/nubes');
//      var s2 = nubes.sentinel2;
//      var limpia = s2.preparar(imagen, PARAMS.scale);   // sin nubes, en reflectancia, bandas blue..swir2, a scale m
// Cada sensor tiene:
//   colecciones, propiedad_nubes (% de nubes de la escena), escala (m), margen (m alrededor de cada nube)
//   coleccion(aoi, inicio, fin)  escenas del sensor sobre el area (fin excluido)
//   nubes(img)                   1 donde hay nube, sombra o cirro segun su banda de calidad
//   reflectancia(img, scale)     bandas blue, green, red, nir, swir, swir2 en reflectancia (0-1), SIN mascara
//   preparar(img, scale)         reflectancia sin nubes
//   preparar_estricto(img, scale) reflectancia sin nubes ni `margen` metros alrededor (bordes y nubes finas que la
//                                banda de calidad no marca); la usa el relleno para no meter restos de nube
//   `scale` (m, opcional) = tamano de pixel del producto: TODAS las bandas quedan a ese tamano segun su resolucion
//   nativa (banda mas gruesa -> bilineal, mas fina -> promedio, igual -> intacta); sin `scale`, la nativa de cada una.

var NOMBRES = ['blue', 'green', 'red', 'nir', 'swir', 'swir2'];

var MAX_PIXELES_PROMEDIO = 1024;   // pixeles nativos por pixel de salida al bajar resolucion (limite de GEE)

var TOLERANCIA_ESCALA_M = 0.5;      // una banda "ya esta" a `scale` si su pixel nativo difiere menos que esto

function sensor(def) {
  // Lleva CADA banda (ya enmascarada) a `scale` metros, el tamano de pixel del producto, segun su resolucion nativa:
  //   mas gruesa que `scale` (swir de 20 m pedido a 10 m) -> bilineal: variable continua, sin escalones;
  //   mas fina (10 m pedido a 30 m)                      -> promedio de los pixeles nativos que caen en cada pixel;
  //   igual                                              -> intacta: conserva sus pixeles originales (no se interpola).
  // Sin `scale` cada banda queda en su resolucion nativa. La mascara de nubes se aplica ANTES, a la resolucion nativa
  // (una clase no se interpola). Conserva las propiedades de la escena (fecha, nubes...).
  function bandaAEscala(banda, scale) {
    var nativa = banda.projection().nominalScale();
    var promedio = banda.reduceResolution({reducer: ee.Reducer.mean(), maxPixels: MAX_PIXELES_PROMEDIO})
                        .reproject({crs: banda.projection().crs(), scale: scale});
    return ee.Image(ee.Algorithms.If(nativa.subtract(scale).abs().lt(TOLERANCIA_ESCALA_M), banda,
                    ee.Algorithms.If(nativa.gt(scale), banda.resample('bilinear'), promedio)));
  }
  function aEscala(img, scale) {
    if (!scale) return img;
    img = ee.Image(img);
    var bandas = NOMBRES.map(function (nombre) { return bandaAEscala(img.select(nombre), scale); });
    return img.addBands(ee.Image.cat(bandas), null, true);
  }
  function reflectancia(img, scale) {
    img = ee.Image(img);
    var bandas = img.select(def.bandas, NOMBRES).multiply(def.factor).add(def.suma);
    return aEscala(img.addBands(bandas, null, true).select(NOMBRES), scale);
  }
  return {
    nombre: def.nombre,
    colecciones: def.colecciones,
    propiedad_nubes: def.propiedad_nubes,
    escala: def.escala,
    margen: def.margen,
    nubes: def.nubes,
    reflectancia: reflectancia,
    coleccion: function (aoi, inicio, fin) {
      var col = ee.ImageCollection(def.colecciones[0]);
      def.colecciones.slice(1).forEach(function (id) { col = col.merge(ee.ImageCollection(id)); });
      return col.filterBounds(aoi).filterDate(inicio, fin);
    },
    preparar: function (img, scale) {
      return aEscala(reflectancia(img).updateMask(def.nubes(img).not()), scale);
    },
    preparar_estricto: function (img, scale) {
      var ampliada = def.nubes(img).focalMax({radius: def.margen, units: 'meters'});
      return aEscala(reflectancia(img).updateMask(ampliada.not()), scale);
    }
  };
}

// Bits de la banda QA_PIXEL de Landsat Collection 2 que marcan un pixel malo.
function bitsActivos(qa, bits) {
  return bits.slice(1).reduce(function (malo, b) { return malo.or(qa.bitwiseAnd(1 << b).neq(0)); },
                              qa.bitwiseAnd(1 << bits[0]).neq(0));
}

// Sentinel-2 L2A: clases SCL 3 (sombra), 8 y 9 (nube media y alta) y 10 (cirro). La nieve (11) no se quita.
exports.sentinel2 = sensor({
  nombre: 'Sentinel-2 L2A',
  colecciones: ['COPERNICUS/S2_SR_HARMONIZED'],
  propiedad_nubes: 'CLOUDY_PIXEL_PERCENTAGE',
  escala: 10,
  margen: 60,
  bandas: ['B2', 'B3', 'B4', 'B8', 'B11', 'B12'],
  factor: 0.0001,
  suma: 0,
  nubes: function (img) {
    var scl = ee.Image(img).select('SCL');
    return scl.eq(3).or(scl.eq(8)).or(scl.eq(9)).or(scl.eq(10));
  }
});

// Landsat 8 y 9 Collection 2 nivel 2: QA_PIXEL bits 1 (nube dilatada), 2 (cirro), 3 (nube) y 4 (sombra).
exports.landsat89 = sensor({
  nombre: 'Landsat 8/9 C2 L2',
  colecciones: ['LANDSAT/LC08/C02/T1_L2', 'LANDSAT/LC09/C02/T1_L2'],
  propiedad_nubes: 'CLOUD_COVER',
  escala: 30,
  margen: 90,
  bandas: ['SR_B2', 'SR_B3', 'SR_B4', 'SR_B5', 'SR_B6', 'SR_B7'],
  factor: 0.0000275,
  suma: -0.2,
  nubes: function (img) { return bitsActivos(ee.Image(img).select('QA_PIXEL'), [1, 2, 3, 4]); }
});

// Landsat 4, 5 y 7 Collection 2 nivel 2: QA_PIXEL bits 1 (nube dilatada), 3 (nube) y 4 (sombra); sin banda de cirro.
exports.landsat457 = sensor({
  nombre: 'Landsat 4/5/7 C2 L2',
  colecciones: ['LANDSAT/LT04/C02/T1_L2', 'LANDSAT/LT05/C02/T1_L2', 'LANDSAT/LE07/C02/T1_L2'],
  propiedad_nubes: 'CLOUD_COVER',
  escala: 30,
  margen: 90,
  bandas: ['SR_B1', 'SR_B2', 'SR_B3', 'SR_B4', 'SR_B5', 'SR_B7'],
  factor: 0.0000275,
  suma: -0.2,
  nubes: function (img) { return bitsActivos(ee.Image(img).select('QA_PIXEL'), [1, 3, 4]); }
});
