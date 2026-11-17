"""Pruebas de normalización de autores y referencias APA 7."""
from backend.app.citacion_apa.apa import cita_en_texto, lista_autores_apa, referencia_apa
from backend.app.citacion_apa.autores import Autor, iniciales, normalizar_autor, normalizar_autores

ARTICULO = {
    "tipo": "article",
    "autores": "Silvia María Morales Gómez;Jeimy Nathaly Parra",
    "anio": "2008",
    "titulo": "Introducción para enseñar el concepto de conservación",
    "revista_o_editorial": "Góndola",
    "volumen": "3",
    "numero": "1",
    "paginas": "1-9",
    "doi": "10.14483/23464712.5251",
    "url_fuente": "https://ejemplo.org/a",
}

CAPITULO = {
    "tipo": "capitulo_libro",
    "autores": "Paul Flowers;Klaus Theopold;Richard Langley;William R. Robinson, PhD",
    "anio": "2022",
    "titulo": "Átomos, moléculas e iones",
    "revista_o_editorial": "OpenStax",
    "paginas": "75-130",
    "libro_titulo": "Química 2ed",
    "url_fuente": "https://openstax.org/details/books/química-2ed",
    "num_paginas_pdf": "56",
}


def test_formato_apellido_coma_nombre():
    assert normalizar_autor("Michán, Shaday") == Autor("Michán", "Shaday")
    assert normalizar_autor("Maldonado, A").formato_apa() == "Maldonado, A."


def test_nombre_con_particula_en_formato_coma():
    assert normalizar_autor("Yeves, Alejandra del Milagro").formato_apa() == "Yeves, A. M."
    assert normalizar_autor("De Giusti, Verónica Celeste").formato_apa() == "De Giusti, V. C."


def test_quita_grado_academico():
    assert normalizar_autor("William R. Robinson, PhD").formato_apa() == "Robinson, W. R."


def test_inicial_intermedia_indica_formato_anglosajon():
    assert normalizar_autor("Stephen D. Druger").formato_apa() == "Druger, S. D."
    assert normalizar_autor("Edw. S. Ginsberg").formato_apa() == "Ginsberg, E. S."


def test_cuatro_palabras_dos_apellidos():
    assert normalizar_autor("Silvia María Morales Gómez").formato_apa() == "Morales Gómez, S. M."


def test_tres_palabras_un_nombre_dos_apellidos():
    assert normalizar_autor("Leidy Martínez Ibañez").formato_apa() == "Martínez Ibañez, L."


def test_excepcion_documentada_tiene_prioridad():
    assert normalizar_autor("Jeimy Nathaly Parra").formato_apa() == "Parra, J. N."


def test_particulas_se_unen_al_apellido():
    assert normalizar_autor("Lucas dos Santos Fernandes").formato_apa() == "dos Santos Fernandes, L."
    assert normalizar_autor("Iván de Jesús Arellano Palma").formato_apa() == "Arellano Palma, I. J."


def test_descarta_afiliacion_colada_en_autores():
    autores = normalizar_autores("Jaime Ortega Reyna;Departamento de Política y Cultura, Universidad Autónoma Metropolitana")
    assert [a.formato_apa() for a in autores] == ["Ortega Reyna, J."]


def test_iniciales_compuestas():
    assert iniciales("Jean-Paul") == "J.-P."


def test_lista_de_autores_mas_de_20():
    autores = [Autor(f"Apellido{i}", "Ana") for i in range(1, 23)]
    texto = lista_autores_apa(autores)
    assert "Apellido19, A., . . . Apellido22, A." in texto
    assert "Apellido20" not in texto


def test_referencia_articulo():
    assert referencia_apa(ARTICULO) == (
        "Morales Gómez, S. M. y Parra, J. N. (2008). Introducción para enseñar el concepto de conservación. "
        "*Góndola*, *3*(1), 1–9. https://doi.org/10.14483/23464712.5251"
    )


def test_referencia_articulo_omite_campos_vacios():
    fila = dict(ARTICULO, volumen="", numero="", paginas="", doi="")
    assert referencia_apa(fila).endswith("conservación. *Góndola*. https://ejemplo.org/a")


def test_referencia_capitulo():
    assert referencia_apa(CAPITULO) == (
        "Flowers, P., Theopold, K., Langley, R. y Robinson, W. R. (2022). Átomos, moléculas e iones. "
        "En *Química 2ed* (pp. 75–130). OpenStax. https://openstax.org/details/books/química-2ed"
    )


def test_referencia_capitulo_con_paginas_impresas():
    assert "(pp. 61–116)" in referencia_apa(CAPITULO, desfase_impreso=60)


def test_referencia_libro_completo():
    libro = {
        "tipo": "libro",
        "autores": "Ramírez Granados, Gabriela Saraith; Enríquez Barajas, María Isabel Olimpia",
        "anio": "2024",
        "titulo": "Libro de texto para la asignatura de Biología 1",
        "revista_o_editorial": "Colegio de Ciencias y Humanidades, UNAM",
    }
    assert referencia_apa(libro) == (
        "Ramírez Granados, G. S. y Enríquez Barajas, M. I. O. (2024). "
        "*Libro de texto para la asignatura de Biología 1*. Colegio de Ciencias y Humanidades, UNAM."
    )


def test_sin_anio_usa_sf():
    assert "(s. f.)" in referencia_apa(dict(ARTICULO, anio=""))


def test_cita_en_texto():
    assert cita_en_texto(ARTICULO, 4) == "(Morales Gómez y Parra, 2008, p. 4)"
    assert cita_en_texto(CAPITULO, 80) == "(Flowers et al., 2022, p. 80)"
    assert cita_en_texto({"autores": "Michán, Shaday", "anio": "2011"}) == "(Michán, 2011)"
