r"""Importa la entrega de un compañero (hoja `plantilla_datos` exportada a CSV) al catálogo real.

Valida todo (materia, PDF, duplicados, autores, año, páginas, calidad del PDF) y convierte cada
fila al formato de catalogo.csv. El PDF se nombra con el TÍTULO del texto (cualquier nombre .pdf);
se guarda con un nombre saneado para Windows (sin los caracteres \ / : * ? " < > |) en `<materia>/<nombre>.pdf`
dentro del corpus, y el id se asigna solo: `<materia>_<NN>` con el siguiente número libre.
En el CSV de preguntas, `documento` puede ser el nombre del PDF, el título o el id.
Opcionalmente agrega preguntas al set de evaluación.

Uso (desde Codigo/):
    python -m backend.app.ingesta.importar_entrega entrega.csv [--preguntas preguntas.csv] [--aplicar]

Sin --aplicar solo valida y muestra lo que haría (simulacro). Si hay algún error no se escribe nada
y el código de salida es 1.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from backend.app.config import obtener_configuracion
from backend.app.ingesta.catalogo import interpretar_rango_paginas, leer_catalogo

MATERIAS_VALIDAS = ("fisica", "quimica", "biologia", "historia_mexico", "geografia_mexico")
ALIAS_MATERIA = {
    "geografia": "geografia_mexico",
    "geografia_de_mexico": "geografia_mexico",
    "historia": "historia_mexico",
    "historia_de_mexico": "historia_mexico",
}
LICENCIA_POR_DEFECTO = "Acceso abierto (licencia por confirmar)"
TIPO_POR_DEFECTO = "articulo"

MIN_HOJAS = 5
MAX_HOJAS = 40
MIN_CARACTERES_POR_HOJA = 200
ALTO_SOBRE_ANCHO_PAGINA_WEB = 2.0  # una sola hoja mucho más alta que ancha: impresión de página web

PATRON_ANIO = re.compile(r"^\d{4}$")

COLUMNAS_ENTREGA = (
    "archivo", "materia", "tema", "titulo", "autores", "anio", "revista_o_editorial",
    "volumen", "numero", "paginas", "doi_o_liga", "revisado_por",
)
COLUMNAS_OBLIGATORIAS = ("archivo", "materia", "tema", "titulo", "anio")

RUTA_EVALUACION = Path(__file__).resolve().parents[3] / "tests" / "evaluacion" / "set_evaluacion.json"


# --------------------------------------------------------------------------- conversiones puras

def normalizar_clave(texto: str) -> str:
    """Minúsculas, sin acentos, espacios y guiones convertidos en '_'."""
    sin_acentos = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[\s_-]+", "_", sin_acentos.strip().lower()).strip("_")


def normalizar_materia(texto: str) -> str | None:
    """Materia válida del sistema, o None si no se reconoce."""
    clave = normalizar_clave(texto)
    clave = ALIAS_MATERIA.get(clave, clave)
    return clave if clave in MATERIAS_VALIDAS else None


def nombre_base(archivo: str) -> str:
    """Solo el nombre del archivo, sin carpetas (acepta / y \\)."""
    return re.split(r"[\\/]", (archivo or "").strip())[-1].strip()


CARACTERES_NO_PERMITIDOS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def sanear_nombre_pdf(archivo: str) -> tuple[str | None, str | None]:
    """(nombre saneado para Windows terminado en .pdf, error). Exactamente uno de los dos es None."""
    base = nombre_base(archivo)
    if not base.lower().endswith(".pdf"):
        return None, f"el nombre `{base}` no termina en .pdf; usa el título del texto como nombre del PDF."
    cuerpo = CARACTERES_NO_PERMITIDOS.sub("", base[:-4])
    cuerpo = re.sub(r"\s+", " ", cuerpo).strip(" .")
    if not cuerpo:
        return None, f"el nombre `{base}` queda vacío tras quitar los caracteres no permitidos."
    return f"{cuerpo}.pdf", None


def clave_tolerante(texto: str) -> str:
    """Comparación tolerante: sin acentos, minúsculas, sin signos, espacios colapsados."""
    sin_acentos = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", sin_acentos.lower()).strip()


def _clave_documento(texto: str) -> str:
    base = nombre_base(texto)
    if base.lower().endswith(".pdf"):
        base = base[:-4]
    return clave_tolerante(base)


def siguiente_id(ids_ocupados: set[str], materia: str) -> str:
    """`<materia>_<NN>` con el siguiente número libre; ignora ids con otros patrones."""
    patron = re.compile(rf"{re.escape(materia)}_(\d+)")
    numeros = [int(m.group(1)) for i in ids_ocupados if (m := patron.fullmatch(i))]
    n = max(numeros, default=0) + 1
    while f"{materia}_{n:02d}" in ids_ocupados:
        n += 1
    return f"{materia}_{n:02d}"


def separar_doi_url(doi_o_liga: str) -> tuple[str, str]:
    """(doi, url_fuente) a partir de la columna doi_o_liga."""
    valor = (doi_o_liga or "").strip()
    if not valor:
        return "", ""
    pos = valor.lower().find("doi.org/")
    if pos >= 0:
        return valor[pos + len("doi.org/"):].strip(), ""
    if valor.startswith("10."):
        return valor, ""
    return "", valor


def convertir_autores(autores: str) -> tuple[str, str | None]:
    """(autores en formato del catálogo con ';', aviso o None)."""
    texto = (autores or "").strip()
    if ";" in texto:
        return "; ".join(p.strip() for p in texto.split(";") if p.strip()), None
    if "," not in texto:
        return texto, None
    partes = [p.strip() for p in texto.split(",") if p.strip()]
    palabras = [len(p.split()) for p in partes]
    if all(n >= 2 for n in palabras):
        return "; ".join(partes), None
    if len(partes) == 2 and any(n == 1 for n in palabras):
        return texto, None  # un solo autor "Apellido, Nombre"
    return texto, (
        f"no se pudo decidir el formato de autores `{texto}`; revísalo a mano "
        "(separa autores con ';')."
    )


@dataclass
class ResultadoPdf:
    hojas: int = 0
    avisos: list[str] = field(default_factory=list)
    errores: list[str] = field(default_factory=list)


def revisar_pdf(ruta_pdf: Path) -> ResultadoPdf:
    """Número de hojas y chequeos de calidad (escaneado, longitud, impresión web)."""
    import pymupdf

    resultado = ResultadoPdf()
    try:
        doc = pymupdf.open(str(ruta_pdf))
    except Exception as error:  # noqa: BLE001 - cualquier fallo de apertura es un error de la fila
        resultado.errores.append(f"no se pudo abrir el PDF ({error}).")
        return resultado
    with doc:
        resultado.hojas = doc.page_count
        if resultado.hojas == 0:
            resultado.errores.append("el PDF no tiene hojas.")
            return resultado
        caracteres = sum(len(pagina.get_text().strip()) for pagina in doc)
        promedio = caracteres / resultado.hojas
        if promedio < MIN_CARACTERES_POR_HOJA:
            resultado.errores.append(
                f"el PDF parece escaneado (promedio {promedio:.0f} caracteres de texto por hoja, "
                f"mínimo {MIN_CARACTERES_POR_HOJA}); consigue una versión con texto seleccionable."
            )
        if resultado.hojas < MIN_HOJAS:
            resultado.avisos.append(f"el PDF tiene solo {resultado.hojas} hoja(s) (< {MIN_HOJAS}).")
        elif resultado.hojas > MAX_HOJAS:
            resultado.avisos.append(f"el PDF tiene {resultado.hojas} hojas (> {MAX_HOJAS}).")
        if resultado.hojas == 1:
            rect = doc[0].rect
            if rect.width and rect.height / rect.width > ALTO_SOBRE_ANCHO_PAGINA_WEB:
                resultado.avisos.append(
                    "una sola hoja muy alta: parece una impresión de página web, no el artículo."
                )
    return resultado


# --------------------------------------------------------------------------- filas de la entrega

@dataclass
class ResultadoFila:
    numero: int  # línea de datos (1 = primera fila tras el encabezado)
    etiqueta: str
    id_doc: str = ""
    nombre_original: str = ""
    titulo: str = ""
    fila_catalogo: dict[str, str] | None = None
    avisos: list[str] = field(default_factory=list)
    errores: list[str] = field(default_factory=list)

    @property
    def estado(self) -> str:
        return "ERROR" if self.errores else ("AVISO" if self.avisos else "OK")


def convertir_fila(
    fila: dict[str, str],
    numero: int,
    ruta_corpus: Path,
    ids_ocupados: set[str],
    archivos_ocupados: set[str],
    titulos_existentes: set[str],
    tipo: str = TIPO_POR_DEFECTO,
    licencia: str = LICENCIA_POR_DEFECTO,
) -> ResultadoFila:
    """Valida y convierte una fila de la entrega.

    `ids_ocupados` (ids del catálogo + los ya asignados en la entrega) y `archivos_ocupados`
    (en minúsculas) se van acumulando; `titulos_existentes` son claves tolerantes del catálogo.
    """
    original = nombre_base(fila.get("archivo", ""))
    res = ResultadoFila(numero, original or f"fila {numero}", nombre_original=original,
                        titulo=fila.get("titulo", ""))
    for columna in columnas_vacias(fila):
        res.errores.append(f"falta el valor de `{columna}`.")

    materia = normalizar_materia(fila.get("materia", ""))
    if fila.get("materia") and materia is None:
        res.errores.append(
            f"materia desconocida `{fila['materia']}`; válidas: {', '.join(MATERIAS_VALIDAS)} "
            "(también `geografia` e `historia`)."
        )

    archivo = None
    nombre = None
    if fila.get("archivo"):
        nombre, error = sanear_nombre_pdf(fila["archivo"])
        if error:
            res.errores.append(error)
        elif nombre != original:
            res.avisos.append(f"el nombre del PDF se saneó para Windows: `{original}` -> `{nombre}`.")
    if materia and nombre:
        archivo = f"{materia}/{nombre}"
        if archivo.lower() in archivos_ocupados:
            res.errores.append(f"el archivo `{archivo}` ya está en el catálogo o se repite en la entrega.")
        archivos_ocupados.add(archivo.lower())
    if materia:
        res.id_doc = siguiente_id(ids_ocupados, materia)
        ids_ocupados.add(res.id_doc)
    id_doc = res.id_doc
    if fila.get("titulo") and clave_tolerante(fila["titulo"]) in titulos_existentes:
        res.avisos.append(f"el título `{fila['titulo']}` ya existe en el catálogo.")

    anio = fila.get("anio", "")
    if anio and not PATRON_ANIO.match(anio):
        res.errores.append(f"anio `{anio}` no es de 4 dígitos.")

    paginas = fila.get("paginas", "")
    if paginas and interpretar_rango_paginas(paginas) is None:
        res.avisos.append(f"paginas `{paginas}` no es un rango interpretable (p. ej. 26-41).")

    autores, aviso_autores = convertir_autores(fila.get("autores", ""))
    if aviso_autores:
        res.avisos.append(aviso_autores)
    if not autores:
        res.avisos.append("sin autores.")
    if not fila.get("revisado_por"):
        res.avisos.append("sin `revisado_por` (validado_por quedará vacío).")

    hojas = ""
    if archivo:
        ruta_pdf = ruta_corpus / archivo
        if not ruta_pdf.is_file():
            res.errores.append(
                f"no existe el PDF `{nombre}`; cópialo con ese nombre exacto a la carpeta `{ruta_pdf.parent}`."
            )
        else:
            pdf = revisar_pdf(ruta_pdf)
            res.errores.extend(pdf.errores)
            res.avisos.extend(pdf.avisos)
            hojas = str(pdf.hojas) if pdf.hojas else ""

    if not res.errores:
        doi, url = separar_doi_url(fila.get("doi_o_liga", ""))
        res.fila_catalogo = {
            "id": id_doc,
            "archivo": archivo,
            "materia": materia,
            "topico": normalizar_clave(fila.get("tema", "")),
            "titulo": fila.get("titulo", ""),
            "autores": autores,
            "anio": anio,
            "tipo": tipo,
            "revista_o_editorial": fila.get("revista_o_editorial", ""),
            "libro_titulo": "",
            "volumen": fila.get("volumen", ""),
            "numero": fila.get("numero", ""),
            "paginas": paginas,
            "pagina_inicio_en_libro": "",
            "num_paginas_pdf": hojas,
            "doi": doi,
            "url_fuente": url,
            "licencia": licencia,
            "validado_por": fila.get("revisado_por", ""),
        }
    return res


def columnas_vacias(fila: dict[str, str]) -> list[str]:
    """Columnas obligatorias vacías en la fila."""
    return [c for c in COLUMNAS_OBLIGATORIAS if not fila.get(c, "").strip()]


# --------------------------------------------------------------------------- lectura de CSV

def leer_csv_tabla(ruta: Path) -> list[dict[str, str]]:
    """Lee un CSV exportado de Sheets/Excel (utf-8 con o sin BOM, o cp1252; coma o punto y coma)."""
    crudo = ruta.read_bytes()
    try:
        texto = crudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = crudo.decode("cp1252")
    primera = texto.splitlines()[0] if texto.strip() else ""
    delimitador = ";" if primera.count(";") > primera.count(",") else ","
    lector = csv.DictReader(io.StringIO(texto, newline=""), delimiter=delimitador)
    filas = []
    for fila in lector:
        limpia = {normalizar_clave(k or ""): (v or "").strip() for k, v in fila.items() if k}
        if any(limpia.values()):
            filas.append(limpia)
    return filas


# --------------------------------------------------------------------------- preguntas

def _clave_pregunta(texto: str) -> str:
    return clave_tolerante(texto)


def construir_indice_documentos(
    catalogo: list[dict], resultados: list[ResultadoFila]
) -> dict[str, set[str]]:
    """clave tolerante -> ids, con id, nombre del PDF (original y saneado) y título de cada documento."""
    indice: dict[str, set[str]] = {}

    def agregar(texto: str, id_doc: str, como_documento: bool = True) -> None:
        clave = _clave_documento(texto) if como_documento else clave_tolerante(texto)
        if clave and id_doc:
            indice.setdefault(clave, set()).add(id_doc)

    for f in catalogo:
        agregar(f.get("id", ""), f.get("id", ""))
        agregar(f.get("archivo", ""), f.get("id", ""))
        agregar(f.get("titulo", ""), f.get("id", ""), como_documento=False)
    for r in resultados:
        agregar(r.id_doc, r.id_doc)
        agregar(r.nombre_original, r.id_doc)
        nombre, _ = sanear_nombre_pdf(r.nombre_original)
        agregar(nombre or "", r.id_doc)
        agregar(r.titulo, r.id_doc, como_documento=False)
    return indice


def resolver_documento(documento: str, indice: dict[str, set[str]]) -> str | None:
    """Id del documento o None si no se resuelve (o es ambiguo). Prueba como nombre/id y como título."""
    for clave in (_clave_documento(documento), clave_tolerante(documento)):
        ids = indice.get(clave, set())
        if len(ids) == 1:
            return next(iter(ids))
    return None


def siguiente_id_pregunta(entradas: list[dict], prefijo: str) -> int:
    """Número siguiente libre para ids `<prefijo>NN` (cr01, sr01...)."""
    numeros = [
        int(m.group(1)) for e in entradas
        if (m := re.fullmatch(rf"{prefijo}(\d+)", str(e.get("id", ""))))
    ]
    return max(numeros, default=0) + 1


def convertir_preguntas(
    filas: list[dict[str, str]],
    indice_documentos: dict[str, set[str]],
    evaluacion: dict,
) -> tuple[list[dict], list[dict], list[str], list[str]]:
    """(nuevas con_respuesta, nuevas sin_respuesta, avisos, errores)."""
    con, sin = evaluacion.get("con_respuesta", []), evaluacion.get("sin_respuesta", [])
    vistas = {_clave_pregunta(e.get("pregunta", "")) for e in con + sin}
    n_cr, n_sr = siguiente_id_pregunta(con, "cr"), siguiente_id_pregunta(sin, "sr")
    nuevas_con: list[dict] = []
    nuevas_sin: list[dict] = []
    avisos: list[str] = []
    errores: list[str] = []
    for i, fila in enumerate(filas, start=1):
        pregunta = fila.get("pregunta", "").strip()
        if (fila.get("materia", "").upper().startswith("EJEMPLO")
                or pregunta.upper().startswith("EJEMPLO") or not pregunta):
            continue
        etiqueta = f"pregunta {i}"
        valor = next((v for k, v in fila.items() if k.startswith("tiene_respuesta")), "")
        tiene = normalizar_clave(valor)
        if tiene not in ("si", "no"):
            errores.append(f"{etiqueta}: tiene_respuesta debe ser SI o NO (vino `{valor}`).")
            continue
        materia = None
        if fila.get("materia"):
            materia = normalizar_materia(fila["materia"])
            if materia is None:
                errores.append(f"{etiqueta}: materia desconocida `{fila['materia']}`.")
                continue
        clave = _clave_pregunta(pregunta)
        if clave in vistas:
            avisos.append(f"{etiqueta}: ya existe en el set, se omite (`{pregunta[:50]}`).")
            continue
        if tiene == "si":
            documento = resolver_documento(fila.get("documento", ""), indice_documentos)
            if documento is None:
                errores.append(
                    f"{etiqueta}: el documento `{fila.get('documento', '')}` no corresponde a ninguna "
                    "fila de la entrega ni del catálogo (o es ambiguo). Escribe el título del texto o "
                    "el nombre actual del PDF; los nombres tipo materia_apellido_NN ya no existen."
                )
                continue
            nuevas_con.append({
                "id": f"cr{n_cr:02d}", "pregunta": pregunta, "materia": materia,
                "fuentes_esperadas": [documento],
            })
            n_cr += 1
        else:
            nuevas_sin.append({"id": f"sr{n_sr:02d}", "pregunta": pregunta, "materia": materia})
            n_sr += 1
        vistas.add(clave)
    return nuevas_con, nuevas_sin, avisos, errores


# --------------------------------------------------------------------------- escritura

def _terminador(ruta: Path) -> str:
    return "\r\n" if b"\r\n" in ruta.read_bytes() else "\n"


def agregar_al_catalogo(ruta_catalogo: Path, filas: list[dict[str, str]]) -> None:
    """Agrega filas al final conservando encabezado, orden de columnas y utf-8-sig."""
    terminador = _terminador(ruta_catalogo)
    with open(ruta_catalogo, encoding="utf-8-sig", newline="") as f:
        columnas = next(csv.reader(f))
    contenido = ruta_catalogo.read_bytes()
    with open(ruta_catalogo, "a", encoding="utf-8", newline="") as f:
        if not contenido.endswith(b"\n"):
            f.write(terminador)
        escritor = csv.DictWriter(f, fieldnames=columnas, lineterminator=terminador, restval="")
        escritor.writerows(filas)


def agregar_a_evaluacion(ruta: Path, evaluacion: dict, con: list[dict], sin: list[dict]) -> None:
    """Reescribe el JSON (ensure_ascii=False, indent=2) conservando saltos de línea y final."""
    crudo = ruta.read_bytes()
    evaluacion["con_respuesta"] = evaluacion.get("con_respuesta", []) + con
    evaluacion["sin_respuesta"] = evaluacion.get("sin_respuesta", []) + sin
    texto = json.dumps(evaluacion, ensure_ascii=False, indent=2)
    if crudo.endswith(b"\n"):
        texto += "\n"
    if b"\r\n" in crudo:
        texto = texto.replace("\n", "\r\n")
    with open(ruta, "w", encoding="utf-8", newline="") as f:
        f.write(texto)


# --------------------------------------------------------------------------- E/S

def main(argv: list[str] | None = None, config=None) -> int:
    parser = argparse.ArgumentParser(description="Importa una entrega (CSV de plantilla_datos) al catálogo.")
    parser.add_argument("entrega", type=Path, help="CSV exportado de la hoja plantilla_datos")
    parser.add_argument("--preguntas", type=Path, help="CSV con las preguntas de evaluación")
    parser.add_argument("--aplicar", action="store_true", help="escribe los cambios (sin esto: simulacro)")
    parser.add_argument("--tipo", default=TIPO_POR_DEFECTO, help=f"tipo de documento (def. {TIPO_POR_DEFECTO})")
    parser.add_argument("--licencia", default=LICENCIA_POR_DEFECTO, help="texto de licencia")
    parser.add_argument("--evaluacion", type=Path, default=RUTA_EVALUACION, help="ruta del set_evaluacion.json")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    config = config or obtener_configuracion()
    filas_entrega = leer_csv_tabla(args.entrega)
    if not filas_entrega:
        print("ERROR: la entrega no tiene filas.")
        return 1
    faltan = [c for c in COLUMNAS_OBLIGATORIAS if c not in filas_entrega[0]]
    if faltan:
        print(f"ERROR: faltan columnas en la entrega: {faltan}.")
        return 1

    catalogo = leer_catalogo(config.ruta_catalogo)
    ids_ocupados = {f["id"] for f in catalogo}
    archivos_ocupados = {f.get("archivo", "").replace("\\", "/").lower() for f in catalogo}
    titulos_existentes = {clave_tolerante(f.get("titulo", "")) for f in catalogo} - {""}
    resultados = [
        convertir_fila(f, i, config.ruta_corpus, ids_ocupados, archivos_ocupados, titulos_existentes,
                       args.tipo, args.licencia)
        for i, f in enumerate(filas_entrega, start=1)
    ]

    print(f"== Entrega: {args.entrega} ({len(resultados)} filas) ==")
    for r in resultados:
        print(f"[{r.estado}] fila {r.numero}: {r.etiqueta}")
        for e in r.errores:
            print(f"    ERROR: {e}")
        for a in r.avisos:
            print(f"    AVISO: {a}")
    errores = sum(len(r.errores) for r in resultados)
    nuevas = [r.fila_catalogo for r in resultados if r.fila_catalogo]

    nuevas_con: list[dict] = []
    nuevas_sin: list[dict] = []
    evaluacion: dict = {}
    if args.preguntas:
        evaluacion = json.loads(args.evaluacion.read_text(encoding="utf-8"))
        nuevas_con, nuevas_sin, avisos_p, errores_p = convertir_preguntas(
            leer_csv_tabla(args.preguntas), construir_indice_documentos(catalogo, resultados), evaluacion
        )
        print(f"== Preguntas: {args.preguntas} ==")
        for a in avisos_p:
            print(f"    AVISO: {a}")
        for e in errores_p:
            print(f"    ERROR: {e}")
        errores += len(errores_p)
        print(f"    con respuesta: {len(nuevas_con)}; sin respuesta: {len(nuevas_sin)}")

    if errores:
        print(f"\n{errores} error(es): no se escribe nada. Corrige la entrega y repite.")
        return 1
    if not args.aplicar:
        print(f"\nSimulacro: se agregarían {len(nuevas)} fila(s) a {config.ruta_catalogo}"
              + (f" y {len(nuevas_con) + len(nuevas_sin)} pregunta(s) a {args.evaluacion}" if args.preguntas else "")
              + ". Usa --aplicar para escribir.")
        return 0

    agregar_al_catalogo(config.ruta_catalogo, nuevas)
    print(f"\nAgregadas {len(nuevas)} fila(s) a {config.ruta_catalogo}.")
    if args.preguntas:
        agregar_a_evaluacion(args.evaluacion, evaluacion, nuevas_con, nuevas_sin)
        print(f"Agregadas {len(nuevas_con) + len(nuevas_sin)} pregunta(s) a {args.evaluacion}.")
    print(
        "\nSiguientes pasos (desde Codigo/):\n"
        "  python -m backend.app.ingesta.pipeline\n"
        "  python -m backend.app.recuperacion.indexar\n"
        "ATENCIÓN: NO uses `--materias` en la ingesta seguido de un indexado completo: el indexado "
        "borra del índice los fragmentos que no estén en fragmentos.jsonl."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
