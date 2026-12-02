// AtlasGeo-AI: imagen limpia que cubre el area (lo mantiene AtlasGeo; no lo edites aqui).
// Uso: var cobertura = require('users/<usuario>/<repo>:mosaicos/cobertura');
//      var img = cobertura.mosaico(escenas, nubes.sentinel2, aoi, {scale: PARAMS.scale});   // escenas de buscar
//      var img = cobertura.mosaico(escenas, s, aoi, {scale: PARAMS.scale, fechas_anteriores: true, max_dias: 5,
//                                                    inicio: PARAMS.date_start});
// opciones.scale: resolucion del producto en metros (la que elige el usuario en PARAMS.scale); sin ella, la nativa.
//
// mosaico: imagen de UNA fecha para analisis espaciales.
//   1. Base: la escena con menos nubes sobre el area (mayor cubre_area), con su mascara normal.
//   2. Si no cubre el area, sus huecos (nubes o fuera del tile) se rellenan con los demas tiles del MISMO dia (misma
//      pasada del satelite), sin importar sus nubes totales y con la mascara ESTRICTA del sensor.
//   3. Solo si lo pides (fechas_anteriores: true): relleno con fechas anteriores, hasta max_dias (5) antes y nunca antes
//      de `inicio` ni despues de la base; tambien con la mascara estricta.
//   4. Lo que siga sin dato: si es menos de max_nube_pct (15 %) del area, se completa con la escena base SIN mascara
//      (queda su nube); si es mas, queda sin dato.
//   Bandas extra por pixel: calidad (0 base limpia, 1 relleno del mismo dia, 2 relleno de fecha anterior, 3 nube que
//   se dejo) y fecha (AAAAMMDD). Propiedades: fecha_base, cobertura_pct y composicion_pct ({base, mismo_dia,
//   fecha_anterior, nube}: % del area de cada tipo).
// mediana: compuesto del periodo (mezcla fechas); solo cuando no importa que la imagen sea de un dia.

var COMPLETO = 99.9;
var MAX_NUBE_PCT = 15;
var MAX_DIAS = 5;
var ESCALA_ESTIMACION = 60;
var CALIDAD = {base: 0, mismo_dia: 1, fecha_anterior: 2, nube: 3};

function fecha(img) {
  return ee.Number.parse(ee.Date(ee.Image(img).get('system:time_start')).format('YYYYMMdd'));
}

// Agrega a la imagen preparada las bandas calidad y fecha. La mascara queda BINARIA (solo pixeles enteros con dato):
// mosaic() mezcla en proporcion los pixeles de mascara parcial (bordes de nubes y de tiles), y un pixel mezcla de dos
// escenas no sirve para un analisis ni tiene una calidad o fecha unicas.
function marcar(img, preparada, codigo) {
  var dato = preparada.select(0).mask().eq(1);
  var extra = ee.Image.cat(ee.Image.constant(codigo).toInt32().rename('calidad'),
                           ee.Image.constant(fecha(img)).toInt32().rename('fecha'));
  return preparada.toFloat().addBands(extra).unmask(0, false).updateMask(dato);
}

// % del area de cada tipo de pixel (y el total con dato).
function composicion(img, aoi) {
  var calidad = img.select('calidad');
  var partes = Object.keys(CALIDAD).map(function (n) { return calidad.eq(CALIDAD[n]).unmask(0).rename(n); });
  var suma = ee.Image.cat(partes.concat([ee.Image(1).rename('total')])).reduceRegion({
    reducer: ee.Reducer.sum(), geometry: aoi, scale: ESCALA_ESTIMACION, maxPixels: 1e10, bestEffort: true
  });
  var total = ee.Number(suma.get('total')).max(1);
  return ee.Dictionary(suma.remove(['total']).map(function (k, v) { return ee.Number(v).divide(total).multiply(100); }));
}

function conCobertura(dic) {
  return ee.Number(dic.values().reduce(ee.Reducer.sum()));
}

exports.mosaico = function (escenas, sensor, aoi, opciones) {
  var o = opciones || {};
  var maxNube = o.max_nube_pct === undefined ? MAX_NUBE_PCT : o.max_nube_pct;
  var base = ee.Image(escenas.sort('cubre_area', false).first());
  var dia = ee.Date(ee.Date(base.get('system:time_start')).format('YYYY-MM-dd'));
  var scale = o.scale;
  var baseLimpia = marcar(base, sensor.preparar(base, scale), CALIDAD.base);
  var estricta = function (codigo) {
    return function (img) { return marcar(img, sensor.preparar_estricto(img, scale), codigo); };
  };

  // de abajo hacia arriba: mosaic() deja encima la ultima imagen (la base)
  var capas = ee.ImageCollection([]);
  if (o.fechas_anteriores) {
    var desde = dia.advance(-(o.max_dias || MAX_DIAS), 'day');
    if (o.inicio) {
      desde = ee.Date(ee.Algorithms.If(ee.Date(o.inicio).millis().gt(desde.millis()), ee.Date(o.inicio), desde));
    }
    capas = capas.merge(sensor.coleccion(aoi, desde, dia).sort('system:time_start').map(estricta(CALIDAD.fecha_anterior)));
  }
  capas = capas.merge(sensor.coleccion(aoi, dia, dia.advance(1, 'day')).map(estricta(CALIDAD.mismo_dia)))
               .merge(ee.ImageCollection([baseLimpia]));
  var completa = ee.Number(base.get('cubre_area')).gte(COMPLETO);
  var rellena = ee.Image(ee.Algorithms.If(completa, baseLimpia, capas.mosaic()));

  // Se recorta al area UNA vez, al final: clip() deja mascara parcial en el borde del poligono y un mosaic() posterior
  // mezclaria esos pixeles.
  var hueco = ee.Number(100).subtract(conCobertura(composicion(rellena, aoi)));
  var conNube = ee.ImageCollection([marcar(base, sensor.reflectancia(base, scale), CALIDAD.nube), rellena]).mosaic();
  var img = ee.Image(ee.Algorithms.If(hueco.gt(0).and(hueco.lt(maxNube)), conNube, rellena)).clip(aoi);
  var dic = composicion(img, aoi);
  return img.set({fecha_base: dia.format('YYYY-MM-dd'), cobertura_pct: conCobertura(dic), composicion_pct: dic});
};

exports.mediana = function (escenas, sensor, aoi, opciones) {
  var scale = (opciones || {}).scale;
  var img = escenas.map(function (e) { return sensor.preparar(e, scale); }).median().clip(aoi);
  var pct = img.select(0).mask().gt(0).unmask(0).reduceRegion({
    reducer: ee.Reducer.mean(), geometry: aoi, scale: ESCALA_ESTIMACION, maxPixels: 1e10, bestEffort: true
  }).values().get(0);
  return img.set({fecha_base: 'mediana del periodo', escenas: escenas.size(),
                  cobertura_pct: ee.Number(pct).multiply(100)});
};
