// AtlasGeo-AI: escenas de un sensor sobre el area y el periodo (lo mantiene AtlasGeo; no lo edites aqui).
// Uso: var buscar = require('users/<usuario>/<repo>:escenas/buscar');
//      var escenas = buscar.escenas(nubes.sentinel2, aoi, '2026-08-01', '2026-08-31', 22);
// Filtra por el % de nubes de la escena entera; si asi no queda ninguna, mide las nubes SOBRE el area y se queda con
// las que cumplen (una escena muy nublada en otra parte puede estar limpia sobre tu area). Cada escena sale anotada:
//   nubes_area  % de nube, sombra o cirro sobre la parte del area que cubre la escena
//   cubre_area  % del area con dato limpio de esa escena (100 = la cubre entera sin nubes)
// El fin del periodo se excluye, como en filterDate.

var ESCALA_ESTIMACION = 60;      // m: basta para estimar porcentajes y es rapido

function anotar(sensor, aoi) {
  return function (img) {
    img = ee.Image(img);
    var huella = img.select(0).mask().gt(0).unmask(0);
    var nube = sensor.nubes(img).unmask(0).and(huella);
    var conteo = ee.Image.cat(ee.Image(1).rename('total'), huella.rename('huella'), nube.rename('nube'))
      .reduceRegion({reducer: ee.Reducer.sum(), geometry: aoi, scale: ESCALA_ESTIMACION, maxPixels: 1e10,
                     bestEffort: true});
    var total = ee.Number(conteo.get('total')).max(1);
    var cubierto = ee.Number(conteo.get('huella'));
    var nubes = ee.Number(conteo.get('nube'));
    return img.set({
      nubes_area: ee.Algorithms.If(cubierto.gt(0), nubes.divide(cubierto).multiply(100), 100),
      cubre_area: cubierto.subtract(nubes).divide(total).multiply(100)
    });
  };
}

exports.escenas = function (sensor, aoi, inicio, fin, max_nubes) {
  var anotadas = sensor.coleccion(aoi, inicio, fin).map(anotar(sensor, aoi));
  var porEscena = anotadas.filter(ee.Filter.lt(sensor.propiedad_nubes, max_nubes));
  var porArea = anotadas.filter(ee.Filter.lt('nubes_area', max_nubes));
  return ee.ImageCollection(ee.Algorithms.If(porEscena.size().gt(0), porEscena, porArea));
};
