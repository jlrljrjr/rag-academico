"""Pruebas de backend.app.ingesta.importar_entrega (todo en tmp_path, sin tocar ..\\Fuentes)."""
from __future__ import annotations

import csv
import json
from types import SimpleNamespace

import pymupdf
import pytest

from backend.app.ingesta import importar_entrega as ie
from backend.app.ingesta.catalogo import leer_catalogo

COLUMNAS_CATALOGO = [
    "id", "archivo", "materia", "topico", "titulo", "autores", "anio", "tipo", "revista_o_editorial",
    "libro_titulo", "volumen", "numero", "paginas", "pagina_inicio_en_libro", "num_paginas_pdf",
    "doi", "url_fuente", "licencia", "validado_por",
]
COLUMNAS_ENTREGA = [
    "archivo", "materia", "tema", "titulo", "autores", "anio", "revista_o_editorial", "volumen",
    "numero", "paginas", "doi_o_liga", "revisado_por",
]
PDF_BIO = "Genética de las poblaciones.pdf"
TEXTO_LARGO = "Texto de prueba con contenido suficiente para no parecer escaneado. " * 12


def hacer_pdf(ruta, hojas=6, texto=TEXTO_LARGO, alto=842):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    for _ in range(hojas):
        pagina = doc.new_page(width=595, height=alto)
        pagina.insert_textbox(pymupdf.Rect(40, 40, 555, alto - 40), texto, fontsize=9)
    doc.save(str(ruta))
    doc.close()


def fila_entrega(**cambios):
    base = {
        "archivo": PDF_BIO, "materia": "Biologia", "tema": "Genética Básica",
        "titulo": "Genética de las poblaciones", "autores": "Juan Pérez, Ana López", "anio": "2020",
        "revista_o_editorial": "Revista X", "volumen": "3", "numero": "2", "paginas": "10-25",
        "doi_o_liga": "https://doi.org/10.1000/abc", "revisado_por": "Maria",
    }
    base.update(cambios)
    return base


def escribir_csv(ruta, columnas, filas):
    with open(ruta, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columnas)
        w.writeheader()
        w.writerows(filas)
    return ruta


@pytest.fixture
def entorno(tmp_path):
    corpus = tmp_path / "Fuentes"
    corpus.mkdir()
    catalogo = corpus / "catalogo.csv"
    escribir_csv(catalogo, COLUMNAS_CATALOGO, [
        {"id": "fisica_01", "archivo": "fisica/Óptica básica.pdf", "materia": "fisica", "topico": "x",
         "titulo": "Óptica básica: una introducción", "anio": "2019", "tipo": "articulo", "licencia": "CC"},
        {"id": "fisica_ox_03", "archivo": "fisica/fisica_ox_03.pdf", "materia": "fisica", "topico": "x",
         "titulo": "Otro", "anio": "2019", "tipo": "articulo", "licencia": "CC"},
    ])
    evaluacion = tmp_path / "set_evaluacion.json"
    evaluacion.write_text(json.dumps({
        "descripcion": "d",
        "con_respuesta": [{"id": "cr01", "pregunta": "¿Qué es X?", "materia": "fisica",
                           "fuentes_esperadas": ["fisica_01"]}],
        "sin_respuesta": [{"id": "sr01", "pregunta": "¿Y Z?", "materia": None}],
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    config = SimpleNamespace(ruta_corpus=corpus, ruta_catalogo=catalogo)
    return SimpleNamespace(tmp=tmp_path, corpus=corpus, catalogo=catalogo, evaluacion=evaluacion, config=config)


def estado_catalogo(entorno, ids=("fisica_01", "fisica_ox_03")):
    filas = leer_catalogo(entorno.catalogo)
    return (
        set(ids) if ids else {f["id"] for f in filas},
        {f["archivo"].lower() for f in filas},
        {ie.clave_tolerante(f["titulo"]) for f in filas},
    )


def convertir(entorno, fila, estado=None, **kw):
    ids, archivos, titulos = estado if estado is not None else estado_catalogo(entorno)
    return ie.convertir_fila(fila, 1, entorno.corpus, ids, archivos, titulos, **kw)


# ---------------------------------------------------------------- funciones puras

@pytest.mark.parametrize("entrada,esperado", [
    ("Geografia_Mexico", "geografia_mexico"), ("Geografía", "geografia_mexico"),
    ("Historia", "historia_mexico"), ("Historia de México", "historia_mexico"),
    ("  FÍSICA ", "fisica"), ("Química", "quimica"), ("matematicas", None),
])
def test_normalizar_materia(entrada, esperado):
    assert ie.normalizar_materia(entrada) == esperado


def test_normalizar_clave_topico():
    assert ie.normalizar_clave("Ciclo del  Agua-Dulce") == "ciclo_del_agua_dulce"


def test_sanear_nombre_pdf_ejemplo_real():
    nombre, error = ie.sanear_nombre_pdf("El estudio de la biodiversidad en México: ¿una ruta con dirección?.pdf")
    assert (nombre, error) == ("El estudio de la biodiversidad en México ¿una ruta con dirección.pdf", None)


@pytest.mark.parametrize("entrada,esperado", [
    ("Distribución de la precipitación en la República Mexicana.pdf",
     "Distribución de la precipitación en la República Mexicana.pdf"),
    ('a<b>c|d*e"f.pdf', "abcdef.pdf"),
    ("C:\\x\\Geografia_Mexico/Dos   espacios .  .PDF", "Dos espacios.pdf"),
    ("Título final con punto..pdf", "Título final con punto.pdf"),
])
def test_sanear_nombre_pdf(entrada, esperado):
    assert ie.sanear_nombre_pdf(entrada) == (esperado, None)


def test_sanear_nombre_requiere_pdf_y_no_vacio():
    assert "no termina en .pdf" in ie.sanear_nombre_pdf("titulo.docx")[1]
    assert ie.sanear_nombre_pdf("??.pdf")[0] is None


def test_siguiente_id_ignora_otros_patrones_y_no_repite():
    ids = {"geografia_mexico_01", "geografia_mexico_04", "fisica_ox_03", "fisica_01"}
    assert ie.siguiente_id(ids, "geografia_mexico") == "geografia_mexico_05"
    assert ie.siguiente_id(ids, "fisica") == "fisica_02"
    assert ie.siguiente_id({"fisica_ox_03"}, "fisica") == "fisica_01"
    assert ie.siguiente_id(set(), "quimica") == "quimica_01"


def test_clave_tolerante():
    assert ie.clave_tolerante("¿El Estudio, de la Biodiversidad?") == "el estudio de la biodiversidad"


@pytest.mark.parametrize("entrada,doi,url", [
    ("https://doi.org/10.1/abc", "10.1/abc", ""), ("10.5/xyz", "10.5/xyz", ""),
    ("http://dx.doi.org/10.2/q", "10.2/q", ""), ("https://sitio.mx/art", "", "https://sitio.mx/art"),
    ("", "", ""),
])
def test_separar_doi_url(entrada, doi, url):
    assert ie.separar_doi_url(entrada) == (doi, url)


@pytest.mark.parametrize("entrada,salida,aviso", [
    ("A B; C D", "A B; C D", False),
    ("Juan Pérez, Ana López", "Juan Pérez; Ana López", False),
    ("Pérez, Juan", "Pérez, Juan", False),
    ("Solo Uno", "Solo Uno", False),
    ("Pérez, Juan, López, Ana", "Pérez, Juan, López, Ana", True),
    ("Ana López, Pérez, Luis Gómez", "Ana López, Pérez, Luis Gómez", True),
])
def test_convertir_autores(entrada, salida, aviso):
    texto, msg = ie.convertir_autores(entrada)
    assert texto == salida and (msg is not None) == aviso


# ---------------------------------------------------------------- convertir_fila

def test_fila_ok_convierte_todo(entorno):
    hacer_pdf(entorno.corpus / "biologia" / PDF_BIO)
    r = convertir(entorno, fila_entrega())
    assert r.estado == "OK", (r.errores, r.avisos)
    f = r.fila_catalogo
    assert f["id"] == "biologia_01" and f["archivo"] == f"biologia/{PDF_BIO}"
    assert f["materia"] == "biologia" and f["topico"] == "genetica_basica"
    assert f["tipo"] == "articulo" and f["doi"] == "10.1000/abc" and f["url_fuente"] == ""
    assert f["autores"] == "Juan Pérez; Ana López" and f["validado_por"] == "Maria"
    assert f["licencia"] == ie.LICENCIA_POR_DEFECTO and f["num_paginas_pdf"] == "6"
    assert f["libro_titulo"] == "" and f["pagina_inicio_en_libro"] == ""
    assert list(f) == COLUMNAS_CATALOGO


def test_opciones_tipo_y_licencia(entorno):
    hacer_pdf(entorno.corpus / "biologia" / PDF_BIO)
    r = convertir(entorno, fila_entrega(), tipo="capitulo_libro", licencia="CC BY")
    assert r.fila_catalogo["tipo"] == "capitulo_libro" and r.fila_catalogo["licencia"] == "CC BY"


def test_error_materia_desconocida(entorno):
    r = convertir(entorno, fila_entrega(materia="Matematicas"))
    assert any("materia desconocida" in e for e in r.errores) and r.fila_catalogo is None


def test_nombre_con_signos_se_sanea_con_aviso_y_busca_pdf_saneado(entorno):
    titulo = "El estudio de la biodiversidad en México: ¿una ruta con dirección?"
    hacer_pdf(entorno.corpus / "geografia_mexico" / "El estudio de la biodiversidad en México ¿una ruta con dirección.pdf")
    r = convertir(entorno, fila_entrega(materia="Geografia", archivo=f"{titulo}.pdf", titulo=titulo))
    assert r.estado == "AVISO" and r.fila_catalogo is not None, r.errores
    assert any("saneó" in a for a in r.avisos)
    assert r.fila_catalogo["archivo"] == (
        "geografia_mexico/El estudio de la biodiversidad en México ¿una ruta con dirección.pdf")
    assert r.fila_catalogo["id"] == "geografia_mexico_01"


def test_cualquier_nombre_pdf_vale_sin_error_de_patron(entorno):
    hacer_pdf(entorno.corpus / "biologia" / "mi archivo.pdf")
    r = convertir(entorno, fila_entrega(archivo="mi archivo.pdf"))
    assert r.estado == "OK", (r.errores, r.avisos)


def test_id_consecutivo_en_catalogo_y_dentro_de_la_entrega(entorno):
    estado = estado_catalogo(entorno, ids=("geografia_mexico_01", "geografia_mexico_04", "fisica_ox_03"))
    for nombre in ("Uno.pdf", "Dos.pdf"):
        hacer_pdf(entorno.corpus / "geografia_mexico" / nombre)
    r1 = convertir(entorno, fila_entrega(materia="Geografia", archivo="Uno.pdf", titulo="Uno"), estado)
    r2 = convertir(entorno, fila_entrega(materia="Geografia", archivo="Dos.pdf", titulo="Dos"), estado)
    assert (r1.id_doc, r2.id_doc) == ("geografia_mexico_05", "geografia_mexico_06")
    assert r2.fila_catalogo["id"] == "geografia_mexico_06"


def test_error_archivo_duplicado_en_catalogo_sin_distinguir_mayusculas(entorno):
    hacer_pdf(entorno.corpus / "fisica" / "óptica BÁSICA.pdf")
    r = convertir(entorno, fila_entrega(materia="fisica", archivo="óptica básica.PDF".replace("PDF", "pdf")))
    assert any("ya está en el catálogo" in e for e in r.errores)


def test_error_archivo_repetido_en_la_entrega(entorno):
    hacer_pdf(entorno.corpus / "biologia" / PDF_BIO)
    estado = estado_catalogo(entorno)
    assert convertir(entorno, fila_entrega(), estado).estado == "OK"
    r = convertir(entorno, fila_entrega(archivo=PDF_BIO.upper().replace("PDF", "pdf")), estado)
    assert any("se repite" in e for e in r.errores)


def test_aviso_titulo_ya_existente(entorno):
    hacer_pdf(entorno.corpus / "biologia" / PDF_BIO)
    r = convertir(entorno, fila_entrega(titulo="ÓPTICA básica una introducción"))
    assert r.fila_catalogo is not None and any("ya existe en el catálogo" in a for a in r.avisos)


def test_error_nombre_sin_pdf(entorno):
    r = convertir(entorno, fila_entrega(archivo="Genética.docx"))
    assert any("no termina en .pdf" in e for e in r.errores)


def test_error_anio(entorno):
    r = convertir(entorno, fila_entrega(anio="20x0"))
    assert any("anio" in e for e in r.errores)


def test_error_pdf_inexistente_dice_donde_copiarlo(entorno):
    r = convertir(entorno, fila_entrega())
    assert any("no existe el PDF" in e and PDF_BIO in e and "biologia" in e for e in r.errores)


def test_error_pdf_escaneado(entorno):
    hacer_pdf(entorno.corpus / "biologia" / PDF_BIO, texto="hola")
    r = convertir(entorno, fila_entrega())
    assert any("escaneado" in e for e in r.errores)


def test_avisos_pocas_y_muchas_hojas(entorno):
    hacer_pdf(entorno.corpus / "biologia" / PDF_BIO, hojas=3)
    assert any("solo 3" in a for a in convertir(entorno, fila_entrega()).avisos)
    hacer_pdf(entorno.corpus / "biologia" / PDF_BIO, hojas=41)
    assert any("41 hojas" in a for a in convertir(entorno, fila_entrega()).avisos)


def test_aviso_una_hoja_muy_alta(entorno):
    hacer_pdf(entorno.corpus / "biologia" / PDF_BIO, hojas=1, alto=2500)
    avisos = convertir(entorno, fila_entrega()).avisos
    assert any("página web" in a for a in avisos)


def test_aviso_paginas_y_autores(entorno):
    hacer_pdf(entorno.corpus / "biologia" / PDF_BIO)
    r = convertir(entorno, fila_entrega(paginas="varias", autores="Pérez, Juan, López, Ana"))
    assert r.estado == "AVISO" and len(r.avisos) == 2 and r.fila_catalogo is not None


# ---------------------------------------------------------------- preguntas

def indice_demo():
    catalogo = [{"id": "fisica_01", "archivo": "fisica/Óptica básica.pdf", "titulo": "Óptica básica: una introducción"}]
    res = ie.ResultadoFila(1, "x", id_doc="geografia_mexico_05",
                           nombre_original="El estudio de la biodiversidad en México: ¿una ruta con dirección?.pdf",
                           titulo="El estudio de la biodiversidad en México: ¿una ruta con dirección?")
    return ie.construir_indice_documentos(catalogo, [res])


def test_preguntas_ids_consecutivos_y_dedup():
    evaluacion = {"con_respuesta": [{"id": "cr09", "pregunta": "¿Qué es X?"}],
                  "sin_respuesta": [{"id": "sr03", "pregunta": "¿Y Z?"}]}
    filas = [
        {"materia": "EJEMPLO", "pregunta": "EJEMPLO ¿algo?", "tiene_respuesta (si/no)": "SI"},
        {"materia": "Biologia", "pregunta": "¿Qué es un gen?", "tiene_respuesta (si/no)": "SI", "documento": "geografia_mexico_05"},
        {"materia": "Biologia", "pregunta": "¿Qué es una célula?", "tiene_respuesta": "SI", "documento": "fisica_01.pdf"},
        {"materia": "", "pregunta": "¿Quién ganó el mundial?", "tiene_respuesta": "NO"},
        {"materia": "", "pregunta": "¿Qué es X?", "tiene_respuesta": "SI", "documento": "fisica_01"},
    ]
    con, sin, avisos, errores = ie.convertir_preguntas(filas, indice_demo(), evaluacion)
    assert [p["id"] for p in con] == ["cr10", "cr11"] and [p["id"] for p in sin] == ["sr04"]
    assert con[0] == {"id": "cr10", "pregunta": "¿Qué es un gen?", "materia": "biologia",
                      "fuentes_esperadas": ["geografia_mexico_05"]}
    assert sin[0]["materia"] is None and not errores and len(avisos) == 1


@pytest.mark.parametrize("documento,esperado", [
    ("geografia_mexico_05", "geografia_mexico_05"),
    ("El estudio de la biodiversidad en México: ¿una ruta con dirección?.pdf", "geografia_mexico_05"),
    ("El estudio de la biodiversidad en México ¿una ruta con dirección.pdf", "geografia_mexico_05"),
    ("el estudio de la biodiversidad en mexico una ruta con direccion", "geografia_mexico_05"),
    ("EL ESTUDIO DE LA BIODIVERSIDAD EN MÉXICO: ¿UNA RUTA CON DIRECCIÓN?", "geografia_mexico_05"),
    ("Óptica básica", "fisica_01"), ("optica basica.pdf", "fisica_01"),
    ("Óptica básica: una introducción", "fisica_01"), ("FISICA_01", "fisica_01"),
])
def test_resolver_documento(documento, esperado):
    assert ie.resolver_documento(documento, indice_demo()) == esperado


def test_documento_viejo_geografia_robles_es_error_claro():
    filas = [{"materia": "", "pregunta": "¿P?", "tiene_respuesta": "SI", "documento": "geografia_robles_01.pdf"}]
    _, _, _, errores = ie.convertir_preguntas(filas, indice_demo(), {})
    assert len(errores) == 1 and "geografia_robles_01.pdf" in errores[0]
    assert "título" in errores[0] and "nombre actual del PDF" in errores[0]


def test_pregunta_con_documento_desconocido_es_error():
    filas = [{"materia": "", "pregunta": "¿P?", "tiene_respuesta": "SI", "documento": "no_existe_99"}]
    _, _, _, errores = ie.convertir_preguntas(filas, indice_demo(), {})
    assert len(errores) == 1 and "no corresponde" in errores[0]


# ---------------------------------------------------------------- main (E/S)

def preparar_entrega(entorno, con_preguntas=True, **cambios):
    hacer_pdf(entorno.corpus / "biologia" / PDF_BIO)
    entrega = escribir_csv(entorno.tmp / "entrega.csv", COLUMNAS_ENTREGA, [fila_entrega(**cambios)])
    if not con_preguntas:
        return entrega, None
    preguntas = escribir_csv(
        entorno.tmp / "preguntas.csv",
        ["materia", "pregunta", "tiene_respuesta (SI/NO)", "documento", "pagina", "quien_la_escribio"],
        [
            {"materia": "biologia", "pregunta": "¿Qué es un gen?", "tiene_respuesta (SI/NO)": "SI",
             "documento": "Genética de las poblaciones", "pagina": "2", "quien_la_escribio": "M"},
            {"materia": "", "pregunta": "¿Cuál es la capital de Marte?", "tiene_respuesta (SI/NO)": "NO"},
        ],
    )
    return entrega, preguntas


def correr(entorno, entrega, preguntas=None, aplicar=False):
    argv = [str(entrega), "--evaluacion", str(entorno.evaluacion)]
    if preguntas:
        argv += ["--preguntas", str(preguntas)]
    if aplicar:
        argv.append("--aplicar")
    return ie.main(argv, config=entorno.config)


def test_simulacro_no_escribe(entorno, capsys):
    entrega, preguntas = preparar_entrega(entorno)
    antes = (entorno.catalogo.read_bytes(), entorno.evaluacion.read_bytes())
    assert correr(entorno, entrega, preguntas) == 0
    assert (entorno.catalogo.read_bytes(), entorno.evaluacion.read_bytes()) == antes
    assert "Simulacro" in capsys.readouterr().out


def test_aplicar_escribe_catalogo_y_preguntas(entorno, capsys):
    entrega, preguntas = preparar_entrega(entorno)
    assert correr(entorno, entrega, preguntas, aplicar=True) == 0
    salida = capsys.readouterr().out
    assert "ie.pipeline" not in salida and "--materias" in salida and "indexar" in salida
    assert entorno.catalogo.read_bytes().startswith(b"\xef\xbb\xbf")
    filas = leer_catalogo(entorno.catalogo)
    assert [f["id"] for f in filas] == ["fisica_01", "fisica_ox_03", "biologia_01"]
    assert list(filas[2]) == COLUMNAS_CATALOGO and filas[2]["num_paginas_pdf"] == "6"
    datos = json.loads(entorno.evaluacion.read_text(encoding="utf-8"))
    assert [p["id"] for p in datos["con_respuesta"]] == ["cr01", "cr02"]
    assert datos["con_respuesta"][1]["fuentes_esperadas"] == ["biologia_01"]
    assert [p["id"] for p in datos["sin_respuesta"]] == ["sr01", "sr02"]
    assert "¿Qué es un gen?" in entorno.evaluacion.read_text(encoding="utf-8")  # ensure_ascii=False


def test_error_no_escribe_y_sale_con_1(entorno, capsys):
    entrega, preguntas = preparar_entrega(entorno, anio="abcd")
    antes = (entorno.catalogo.read_bytes(), entorno.evaluacion.read_bytes())
    assert correr(entorno, entrega, preguntas, aplicar=True) == 1
    assert (entorno.catalogo.read_bytes(), entorno.evaluacion.read_bytes()) == antes
    assert "[ERROR]" in capsys.readouterr().out


def test_error_en_preguntas_bloquea_catalogo(entorno):
    entrega, _ = preparar_entrega(entorno, con_preguntas=False)
    malas = escribir_csv(entorno.tmp / "p.csv", ["materia", "pregunta", "tiene_respuesta", "documento"],
                         [{"materia": "", "pregunta": "¿Z?", "tiene_respuesta": "SI", "documento": "nada_00"}])
    antes = entorno.catalogo.read_bytes()
    assert correr(entorno, entrega, malas, aplicar=True) == 1
    assert entorno.catalogo.read_bytes() == antes


def test_caso_real_geografia_pdf_con_signos_y_pregunta_con_nombre_viejo(entorno, capsys):
    titulo = "El estudio de la biodiversidad en México: ¿una ruta con dirección?"
    hacer_pdf(entorno.corpus / "geografia_mexico" / "El estudio de la biodiversidad en México ¿una ruta con dirección.pdf")
    entrega = escribir_csv(entorno.tmp / "geo.csv", COLUMNAS_ENTREGA, [fila_entrega(
        materia="Geografia_Mexico", tema="Biodiversidad", archivo=f"{titulo}.pdf", titulo=titulo)])
    viejas = escribir_csv(entorno.tmp / "viejas.csv", ["materia", "pregunta", "tiene_respuesta", "documento"],
                          [{"materia": "", "pregunta": "¿P?", "tiene_respuesta": "SI",
                            "documento": "geografia_robles_01.pdf"}])
    assert correr(entorno, entrega, viejas, aplicar=True) == 1
    salida = capsys.readouterr().out
    assert "AVISO" in salida and "nombre actual del PDF" in salida
    buenas = escribir_csv(entorno.tmp / "buenas.csv", ["materia", "pregunta", "tiene_respuesta", "documento"],
                          [{"materia": "", "pregunta": "¿P?", "tiene_respuesta": "SI", "documento": titulo}])
    assert correr(entorno, entrega, buenas, aplicar=True) == 0
    assert leer_catalogo(entorno.catalogo)[-1]["id"] == "geografia_mexico_01"
    assert json.loads(entorno.evaluacion.read_text(encoding="utf-8"))["con_respuesta"][-1]["fuentes_esperadas"] == [
        "geografia_mexico_01"]
