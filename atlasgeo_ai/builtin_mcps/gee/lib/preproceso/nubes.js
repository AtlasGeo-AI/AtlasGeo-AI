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
//   `scale` (m, opcional) = resolucion del producto: mas fina que la nativa se interpola bilineal, mas gruesa se
//   promedia; sin `scale`, resolucion nativa de cada banda.

var NOMBRES = ['blue', 'green', 'red', 'nir', 'swir', 'swir2'];

var MAX_PIXELES_PROMEDIO = 1024;   // pixeles nativos por pixel de salida al bajar resolucion (limite de GEE)

function sensor(def) {
  // Lleva la imagen (ya enmascarada) a `scale` metros, la resolucion del producto: mas fina que la nativa -> bilineal
  // (sin escalones en las bandas de menor resolucion); mas gruesa -> promedio de los pixeles nativos. Sin `scale`
  // queda en su resolucion nativa. La mascara de nubes se aplica ANTES, a la resolucion nativa (una clase no se
  // interpola).
  function aEscala(img, scale) {
    if (!scale) return img;
    var suave = img.resample('bilinear');
    if (scale <= def.escala) return suave;
    return suave.reduceResolution({reducer: ee.Reducer.mean(), maxPixels: MAX_PIXELES_PROMEDIO})
                .reproject({crs: img.select(0).projection().crs(), scale: scale});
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
