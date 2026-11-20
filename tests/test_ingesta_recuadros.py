"""Pruebas de la exclusión de recuadros "Compruebe lo aprendido", del número de página impreso
y de la indexación incremental (sin PDFs reales, Ollama ni ChromaDB)."""
from types import SimpleNamespace

from backend.app.ingesta.extraccion import DetectorRecuadros, Linea, PaginaExtraida, candidatos_numero_impreso
from backend.app.ingesta.pipeline import _desfase_impreso
from backend.app.recuperacion import indexar as modulo_indexar
from backend.app.recuperacion.indice import metadatos_para_indice


def _l(texto: str, y0: float, tamano: float = 9.0) -> Linea:
    return Linea(texto, tamano, y0, y0 + 10, False)


def _filtrar(lineas: list[tuple[int, Linea]]) -> tuple[list[str], DetectorRecuadros]:
    detector = DetectorRecuadros()
    conservadas = [l.texto for pagina, l in lineas if not detector.excluir(l, pagina)]
    return conservadas, detector


def test_recuadro_fisica_termina_en_salto_grande():
    conservadas, detector = _filtrar([
        (6, _l("La fuerza neta es la suma vectorial de las fuerzas.", 450)),
        (6, _l("COMPRUEBE LO APRENDIDO 5.3", 504, 10.8)),
        (6, _l("Si una fuerza de 6 MN se aplicara al barco, ¿qué aceleración", 524)),
        (6, _l("experimentaría?", 535)),
        (6, _l("En el ejemplo anterior, hemos tratado únicamente la fuerza neta.", 567)),  # salto 22 pt
    ])
    assert conservadas == [
        "La fuerza neta es la suma vectorial de las fuerzas.",
        "En el ejemplo anterior, hemos tratado únicamente la fuerza neta.",
    ]
    assert detector.recuadros[0].encabezado == "COMPRUEBE LO APRENDIDO 5.3"
    assert len(detector.recuadros[0].lineas) == 2


def test_recuadro_fisica_termina_en_encabezado_y_no_cruza_pagina():
    conservadas, _ = _filtrar([
        (6, _l("COMPRUEBE LO APRENDIDO 5.1", 520, 10.8)),
        (6, _l("Halle la magnitud de la fuerza neta.", 541)),
        (6, _l("INTERACTIVO", 560, 10.8)),
        (6, _l("COMPRUEBE LO APRENDIDO 5.2", 600, 10.8)),
        (6, _l("¿Qué fuerza es mayor?", 620)),
        (7, _l("Texto normal de la página siguiente.", 60)),
    ])
    assert conservadas == ["INTERACTIVO", "Texto normal de la página siguiente."]


def test_recuadro_quimica_sigue_hasta_la_respuesta():
    conservadas, detector = _filtrar([
        (8, _l("Compruebe lo aprendido", 100)),
        (8, _l("Escriba la ecuación balanceada de la reacción:", 113)),
        (8, _l("Escriba ecuaciones moleculares balanceadas.", 183)),  # salto 60 pt (ecuación en imagen)
        (8, _l("Respuesta:", 202)),
        (8, _l("2,04 mol", 213)),
        (8, _l("La estequiometría relaciona las cantidades de reactivos.", 240)),  # salto 17 pt
    ])
    assert conservadas == ["La estequiometría relaciona las cantidades de reactivos."]
    assert detector.recuadros[0].con_respuesta


def test_recuadro_quimica_respuesta_con_punto_termina_en_salto_de_parrafo():
    conservadas, _ = _filtrar([
        (22, _l("Compruebe lo aprendido", 100)),
        (22, _l("Calcule la longitud de onda de una pelota.", 112)),
        (22, _l("Respuesta:", 131)),
        (22, _l("1,9 × 10-34 m.", 142)),
        (22, _l("Nunca pensamos que una pelota lanzada tenga una longitud de onda.", 159)),  # salto 7 pt
    ])
    assert conservadas == ["Nunca pensamos que una pelota lanzada tenga una longitud de onda."]


def test_ejemplo_resuelto_no_se_excluye():
    conservadas, detector = _filtrar([
        (10, _l("EJEMPLO 5.4", 100, 10.8)),
        (10, _l("Solución", 120)),
        (10, _l("La aceleración es la fuerza neta entre la masa.", 133)),
    ])
    assert len(conservadas) == 3 and not detector.recuadros


def test_candidatos_numero_impreso():
    assert candidatos_numero_impreso("370") == [370]
    assert candidatos_numero_impreso("Pág. 32") == [32]
    assert candidatos_numero_impreso("Página 2 de 10") == [2]
    assert candidatos_numero_impreso("40   FUENTES HUMANÍSTICAS 33   DOSSIER") == [40]
    assert candidatos_numero_impreso("FUENTES HUMANÍSTICAS 33   DOSSIER   41") == [41]
    assert candidatos_numero_impreso("5 • Leyes del movimiento de Newton") == []


def _paginas(candidatos_por_pagina: list[list[int]]) -> list[PaginaExtraida]:
    return [PaginaExtraida(numero=i + 1, candidatos_impreso=c) for i, c in enumerate(candidatos_por_pagina)]


def test_desfase_por_votacion_ignora_numeros_constantes():
    # Pie de revista con un número fijo (33) y el número de página real alternando de lado.
    paginas = _paginas([[], [40, 33], [33, 41], [42, 33], [33, 43], [44, 33]])
    assert _desfase_impreso(paginas) == 38


def test_desfase_sin_consenso_usa_formula():
    assert _desfase_impreso(_paginas([[], [], [], [], [], [7]])) is None
    assert _desfase_impreso(_paginas([[], [20], [21], [5]])) == 18  # documento corto: bastan 2 páginas


class _ColeccionFalsa:
    def __init__(self, filas):
        self.filas = {f["id"]: (f["texto"], metadatos_para_indice(f)) for f in filas}
        self.embebidos = 0

    def get(self, include):
        ids = list(self.filas)
        return {"ids": ids, "documents": [self.filas[i][0] for i in ids], "metadatas": [dict(self.filas[i][1]) for i in ids]}

    def delete(self, ids):
        for i in ids:
            del self.filas[i]

    def update(self, ids, metadatas):
        for i, m in zip(ids, metadatas):
            self.filas[i] = (self.filas[i][0], m)

    def upsert(self, ids, embeddings, documents, metadatas):
        self.embebidos += len(ids)
        for i, d, m in zip(ids, documents, metadatas):
            self.filas[i] = (d, m)

    def count(self):
        return len(self.filas)


def _frag(id_, texto, impresa=None):
    return {"id": id_, "id_fuente": "x", "materia": "fisica", "topico": "t", "titulo": "T",
            "pagina_pdf": 1, "pagina_cita": 1, "pagina_impresa": impresa, "texto": texto}


def test_indexado_incremental_borra_obsoletos_y_no_reembebe(monkeypatch):
    viejos = [_frag("a", "uno"), _frag("b", "dos"), _frag("c", "recuadro compruebe lo aprendido")]
    nuevos = [_frag("a", "uno", impresa=27), _frag("b", "dos cambiado"), _frag("d", "nuevo")]
    coleccion = _ColeccionFalsa(viejos)
    monkeypatch.setattr(modulo_indexar, "cargar_fragmentos", lambda _: nuevos)
    monkeypatch.setattr(modulo_indexar, "obtener_coleccion", lambda crear=False: coleccion)
    monkeypatch.setattr(modulo_indexar, "embeber", lambda textos, **_: [[0.0]] * len(textos))
    monkeypatch.setattr(modulo_indexar, "obtener_configuracion", lambda: SimpleNamespace(ruta_procesados=None, embeddings_lote=16))

    resumen = modulo_indexar.indexar()
    assert resumen["eliminados_obsoletos"] == 1
    assert resumen["embebidos_ahora"] == 2  # b (texto cambiado) y d (nuevo)
    assert resumen["metadatos_actualizados"] == 1  # a: solo cambió la página impresa
    assert coleccion.filas["a"][1]["pagina_impresa"] == 27
    assert set(coleccion.filas) == {"a", "b", "d"}

    segunda = modulo_indexar.indexar()
    assert segunda["embebidos_ahora"] == 0 and segunda["metadatos_actualizados"] == 0
