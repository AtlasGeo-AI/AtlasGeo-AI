"""Referencia de la busqueda del cerebro: tools y analisis como los que guarda un usuario y consultas que deben
acertar (`reutilizar`) o NO devolver nada. Cualquier cambio en la busqueda (umbral, piso, palabras) se mide aqui:
mas aciertos sin falsos positivos."""
from __future__ import annotations

import pytest

from atlasgeo_ai.brain import brain as brain_mod
from atlasgeo_ai.brain import references as refs
from atlasgeo_ai.brain.references import Reference

SAVED = [
    ("qgis", "area_hectareas_poligonos", "Calcula el area elipsoidal en hectareas de cada poligono y la agrega como campo"),
    ("arcgispro", "perimetro_km_poligonos", "Calcula el perimetro de cada poligono en kilometros y lo agrega como campo"),
    ("qgis", "densidad_por_km2", "Calcula la densidad de un campo numerico por kilometro cuadrado de cada poligono"),
    ("arcgispro", "ranking_por_campo", "Ordena los elementos por un campo numerico y les asigna su puesto en el ranking"),
    ("qgis", "clases_por_cuantiles", "Clasifica un campo numerico en clases por cuantiles"),
    ("qgis", "porcentaje_sobre_total", "Porcentaje de cada elemento sobre el total de un campo numerico"),
    ("rustgis", "centroide_por_poligono", "Centroide de cada poligono como capa de puntos"),
    ("arcgispro", "indice_compacidad_forma", "Indice de compacidad de forma de cada poligono"),
    ("gee", "Analisis/l8_ndvi_rgb", "NDVI y composicion RGB de Landsat 8 sin nubes sobre el area"),
    ("gee", "Analisis/l8_ndwi_rgb", "NDWI de agua (verde-NIR) y composicion RGB de Landsat 8 sin nubes"),
    ("gee", "Analisis/s2_ndmi", "NDMI de humedad de la vegetacion con Sentinel-2"),
]
HITS = [
    ("area en hectareas de poligonos", "area_hectareas_poligonos"),
    ("perimetro en kilometros de poligonos", "perimetro_km_poligonos"),
    ("densidad de un campo numerico por kilometro cuadrado", "densidad_por_km2"),
    ("densidad por km2", "densidad_por_km2"),
    ("ranking por un campo numerico", "ranking_por_campo"),
    ("clases por cuantiles de un campo", "clases_por_cuantiles"),
    ("porcentaje de cada elemento sobre el total", "porcentaje_sobre_total"),
    ("centroide de cada poligono", "centroide_por_poligono"),
    ("indice de compacidad de forma", "indice_compacidad_forma"),
    ("NDVI y RGB con Landsat 8", "Analisis/l8_ndvi_rgb"),
    ("NDWI agua Landsat 8", "Analisis/l8_ndwi_rgb"),
    ("NDMI humedad Sentinel-2", "Analisis/s2_ndmi"),
]
NOTHING = ["buffer de 500 metros", "area de un buffer", "clasificar suelo en nube lidar", "ortomosaico con fotos de dron",
           "reproyectar capa a UTM", "interseccion de dos capas", "unir tablas por atributo", "NBR de quema con Sentinel-2"]


@pytest.fixture(scope="module")
def cerebro(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("ATLASGEO_HOME", str(tmp_path_factory.mktemp("home")))
    brain_mod.clear_brain_cache()
    for server, ref, summary in SAVED:
        refs.register(Reference(server=server, ref=ref, kind="analisis" if server == "gee" else "tool",
                                summary=summary, run_with=f"run('{ref}')"))
    yield
    brain_mod.clear_brain_cache()
    mp.undo()


@pytest.mark.parametrize("query,ref", HITS)
def test_acierta(cerebro, query, ref):
    assert refs.candidates(query)["reutilizar"]["ref"] == ref


@pytest.mark.parametrize("query", NOTHING)
def test_no_sugiere_lo_que_no_hace(cerebro, query):
    found = refs.candidates(query)
    assert found["reutilizar"] is None and found["parecidas"] == []


def test_las_parecidas_comparten_la_operacion(cerebro):
    parecidas = {p["ref"] for p in refs.candidates("NDVI y RGB con Landsat 8")["parecidas"]}
    assert parecidas == {"Analisis/l8_ndwi_rgb"}                     # mismo sensor, otro indice: candidata, no exacta
