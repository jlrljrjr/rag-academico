"""Pruebas de limpieza y fragmentado (no requieren Ollama)."""
from backend.app.ingesta.catalogo import pagina_cita_formula
from backend.app.ingesta.extraccion import normalizar_clave, unir_lineas
from backend.app.ingesta.fragmentado import dividir_oraciones, fragmentar_parrafos


def _parrafo(oraciones: int, base: str = "La energía cinética depende de la masa y de la rapidez del cuerpo") -> str:
    return " ".join(f"{base} número {i}." for i in range(oraciones))


def test_une_guiones_de_corte_de_linea():
    assert unir_lineas(["La conserva-", "ción de la energía"]) == "La conservación de la energía"


def test_conserva_guiones_legitimos():
    assert unir_lineas(["teorema de trabajo-", "Energía"]) == "teorema de trabajo- Energía"
    assert unir_lineas(["trabajo-energía es", "útil"]) == "trabajo-energía es útil"


def test_normaliza_espacios_al_unir():
    assert unir_lineas(["  hola   ", "", "mundo  "]) == "hola mundo"


def test_normalizar_clave_de_encabezado():
    assert normalizar_clave("Problemas De Desafío") == "problemas de desafio"


def test_fragmentos_respetan_tamano_maximo():
    parrafos = [_parrafo(12), _parrafo(9), _parrafo(20)]
    fragmentos = fragmentar_parrafos(parrafos, tamano=800, traslape=150)
    assert len(fragmentos) > 3
    assert all(len(f) <= 800 for f in fragmentos)


def test_fragmentos_cortan_en_limite_de_oracion():
    fragmentos = fragmentar_parrafos([_parrafo(40)], tamano=800, traslape=150)
    for fragmento in fragmentos:
        assert fragmento.rstrip().endswith("."), fragmento[-40:]


def test_hay_traslape_entre_fragmentos_consecutivos():
    fragmentos = fragmentar_parrafos([_parrafo(40)], tamano=800, traslape=150)
    for anterior, siguiente in zip(fragmentos, fragmentos[1:]):
        ultima = dividir_oraciones(anterior)[-1]
        assert siguiente.startswith(ultima)
        assert len(ultima) <= 150


def test_parrafo_corto_queda_en_un_fragmento():
    assert fragmentar_parrafos(["Un párrafo breve sobre la segunda ley de Newton y la fuerza neta."]) == [
        "Un párrafo breve sobre la segunda ley de Newton y la fuerza neta."
    ]


def test_descarta_fragmentos_minimos():
    assert fragmentar_parrafos(["FIGURA 7.3"]) == []


def test_oracion_gigante_se_corta_por_palabras():
    gigante = "palabra " * 300
    fragmentos = fragmentar_parrafos([gigante.strip()], tamano=800, traslape=150)
    assert all(len(f) <= 800 for f in fragmentos)
    assert len(fragmentos) >= 3


def test_pagina_cita_capitulo_y_articulo():
    capitulo = {"tipo": "capitulo_libro", "pagina_inicio_en_libro": "345"}
    articulo = {"tipo": "article", "pagina_inicio_en_libro": ""}
    assert pagina_cita_formula(capitulo, 1) == 345
    assert pagina_cita_formula(capitulo, 10) == 354
    assert pagina_cita_formula(articulo, 7) == 7
