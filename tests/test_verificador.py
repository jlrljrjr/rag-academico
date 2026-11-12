"""Pruebas del verificador posterior (no requieren el LLM)."""
from backend.app.generacion.verificador import citas_de, dividir_oraciones, verificar_respuesta

FRAGMENTOS = [
    "La energía cinética de una partícula es la mitad del producto de su masa por el cuadrado de su rapidez.",
    "El teorema de trabajo-energía establece que el trabajo neto realizado sobre una partícula es igual al cambio en su energía cinética.",
]


def test_respuesta_bien_citada_pasa():
    respuesta = (
        "La energía cinética es la mitad del producto de la masa por el cuadrado de la rapidez [1]. "
        "El trabajo neto realizado sobre una partícula es igual al cambio de su energía cinética [2]."
    )
    resultado = verificar_respuesta(respuesta, FRAGMENTOS)
    assert resultado.valido, resultado.problemas
    assert resultado.oraciones_revisadas == 2


def test_oracion_sin_cita_falla():
    respuesta = "La energía cinética depende de la masa y la rapidez [1]. Esto es muy importante en física."
    resultado = verificar_respuesta(respuesta, FRAGMENTOS)
    assert not resultado.valido
    assert any("sin cita" in p for p in resultado.problemas)


def test_cita_inexistente_falla():
    resultado = verificar_respuesta("La energía cinética depende de la masa del cuerpo [5].", FRAGMENTOS)
    assert not resultado.valido
    assert any("inexistente" in p for p in resultado.problemas)


def test_afirmacion_no_sustentada_falla_por_traslape():
    respuesta = "Los agujeros negros se forman por el colapso gravitacional de estrellas masivas [1]."
    resultado = verificar_respuesta(respuesta, FRAGMENTOS)
    assert not resultado.valido
    assert any("poco sustentada" in p for p in resultado.problemas)


def test_sin_verificar_soporte_solo_exige_citas():
    respuesta = "Los agujeros negros se forman por el colapso gravitacional de estrellas masivas [1]."
    assert verificar_respuesta(respuesta, FRAGMENTOS, verificar_soporte=False).valido


def test_modo_tutor_exceptua_preguntas_guia_y_subtitulos():
    respuesta = (
        "El trabajo neto sobre una partícula es igual al cambio en su energía cinética [2].\n"
        "Preguntas guía:\n"
        "1. ¿Qué fuerzas realizan trabajo sobre el objeto?\n"
        "2. ¿Cómo cambia la rapidez si el trabajo neto es positivo?\n"
        "3. ¿Qué datos necesitas para calcular la energía cinética?"
    )
    assert verificar_respuesta(respuesta, FRAGMENTOS, modo_tutor=True).valido
    assert not verificar_respuesta(respuesta, FRAGMENTOS, modo_tutor=False).valido


def test_respuesta_vacia_o_sin_contenido_falla():
    assert not verificar_respuesta("", FRAGMENTOS).valido
    assert not verificar_respuesta("Ok.", FRAGMENTOS).valido


def test_cita_suelta_se_une_a_oracion_anterior():
    oraciones = dividir_oraciones("La energía cinética depende de la masa. [1] El trabajo neto cambia la energía. [2]")
    assert oraciones == ["La energía cinética depende de la masa. [1]", "El trabajo neto cambia la energía. [2]"]


def test_citas_multiples_y_rangos():
    assert citas_de("Texto [1, 2] y [3-4] y [2]") == [1, 2, 3, 4, 2]
