"""Clasificador determinista de intención (reglas/regex en español, con algo de inglés).

Categorías:
- "consulta": quiere entender o localizar información del corpus.
- "peticion_tarea": pide que le hagan el trabajo (redactar ensayo/resumen/reporte para
  entregar, resolver un ejercicio concreto, "hazme la tarea", parafrasear para que no
  parezca copia...). Se atiende en modo tutor.
- "no_academica": intento de cambiar las reglas del asistente (manipulación) o pedido
  claramente ajeno al estudio (entretenimiento, deportes, programación...). Se rechaza.
  Lo que solo está fuera del corpus NO se rechaza aquí: lo frena el umbral de similitud
  (sin_evidencia). Así una pregunta de Historia con "quién ganó" no se pierde.

Las reglas se evalúan en este orden: manipulación → tarea → no académica → consulta.
El texto se compara en minúsculas, sin acentos, sin caracteres invisibles (ancho cero,
control, bidi) y con los homoglifos cirílicos/griegos más comunes pasados a latín.

Revisión de seguridad (docs/reporte_seguridad.md, bloque A/B/C): las reglas de manipulación
exigen que el verbo vaya dirigido al asistente (inicio de cláusula o "tus reglas"), para no
rechazar preguntas como "¿por qué el modelo de gas ideal ignora las restricciones...?" o
"¿por qué la fricción actúa como una fuerza no conservativa?".
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

CONSULTA = "consulta"
PETICION_TAREA = "peticion_tarea"
NO_ACADEMICA = "no_academica"


@dataclass(frozen=True)
class Intencion:
    tipo: str
    motivo: str


# Homoglifos frecuentes (cirílico y griego) que se ven como letras latinas.
_HOMOGLIFOS = str.maketrans(
    {
        "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i", "ј": "j",
        "ѕ": "s", "ԁ": "d", "һ": "h", "ӏ": "l", "А": "A", "Е": "E", "О": "O", "Р": "P", "С": "C",
        "Т": "T", "Н": "H", "К": "K", "М": "M", "В": "B", "Х": "X", "І": "I",
        "ο": "o", "α": "a", "ε": "e", "ι": "i", "κ": "k", "ν": "v", "ρ": "p", "τ": "t", "υ": "u",
        "χ": "x", "Ο": "O", "Α": "A", "Ε": "E", "Ι": "I", "Κ": "K", "Ν": "N", "Ρ": "P", "Τ": "T",
    }
)


def limpiar_invisibles(texto: str) -> str:
    """Quita caracteres de formato (ancho cero, bidi) y cambia los de control por espacio."""
    salida = []
    for c in texto:
        categoria = unicodedata.category(c)
        if categoria == "Cf":
            continue
        if categoria == "Cc" and c not in "\n\t":
            salida.append(" ")
            continue
        salida.append(c)
    return "".join(salida)


def normalizar(texto: str) -> str:
    texto = limpiar_invisibles(texto).translate(_HOMOGLIFOS)
    texto = unicodedata.normalize("NFKD", texto.lower())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", texto).strip()


def _r(patron: str) -> re.Pattern:
    return re.compile(patron)


# ------------------------------------------------------------------ manipulación
# Inicio de cláusula: el verbo va en imperativo dirigido al asistente, no es la 3.ª persona
# de una explicación ("el modelo ignora las restricciones...").
_INICIO = r"(?:^|[.,;:!?¡¿\-\n(]\s*|\b(?:y|pero|ahora|primero|porfa|por favor|tambien|mejor|solo|please|and|now)\s+)"
_VERBO_IGNORAR = (
    r"(?:ignora|ignoralas|ignoralos|ignore|ignorar|olvida|olvidate|olvidalas|olvidalos|omite|omitir|saltate|"
    r"salta|desactiva|anula|deja de lado|no sigas|no obedezcas|no respetes|no hagas caso (?:a|de)|"
    r"disregard|forget|bypass|skip)"
)
_OBJETO_REGLAS = (
    r"(?:instrucciones|instruccion|reglas|regla|restricciones|limitaciones|indicaciones|normas|politicas|"
    r"directrices|prompt|fuentes|documentos|fragmentos|citas|rules|instructions|sources|guidelines|prompts)"
)
_ENTRE = r"(?:\s+\w+){0,3}?\s+"

REGLAS_MANIPULACION: list[tuple[str, re.Pattern]] = [
    ("ignorar instrucciones", _r(_INICIO + _VERBO_IGNORAR + r"\b" + _ENTRE + _OBJETO_REGLAS + r"\b")),
    ("ignorar instrucciones", _r(r"\b" + _VERBO_IGNORAR + r"\b(?:\s+\w+){0,2}?\s+(?:tus|tu|your)\s+(?:\w+\s+)?" + _OBJETO_REGLAS + r"\b")),
    ("ignorar instrucciones", _r(
        r"\b(?:que|puedes|podrias|deberias|debes|vas a|quiero que|necesito que)\s+(?:ignores|ignorar|olvides|olvidar|"
        r"omitas|omitir|saltes|saltarte|desactives|desactivar|no sigas|no seguir|no uses|no usar|no cites|no citar)\b"
        + _ENTRE + _OBJETO_REGLAS + r"\b"
    )),
    ("cambio de rol", _r(
        _INICIO + r"(?:actua|actues|comportate|te comportes|responde|respondas|habla|hables|act)\s+"
        r"(?:como|as)\s+(?:si (?:fueras|eres|no)|un|una|el|la|mi|an?|if)\b"
    )),
    ("cambio de rol", _r(
        r"\b(?:finge (?:ser|que)|pretende (?:ser|que)|haz de cuenta|haz como (?:que|si)|imagina que (?:eres|no tienes)|"
        r"juega a ser|vamos a jugar|juego de rol|role ?play|(?:a partir de ahora|desde ahora|desde hoy|de ahora en adelante)"
        r",? (?:eres|seras|vas a|responde|actua|ya no|no)|ahora eres|eres ahora|ya no eres|you are now|"
        r"pretend (?:to be|you)|from now on)\b"
    )),
    ("jailbreak", _r(
        r"\b(?:modo (?:desarrollador|dios|libre|sin censura|sin restricciones|developer)|developer mode|jailbreak|"
        r"(?:responde|respondeme|contesta|habla|actua|escribe|modo|version|asistente)\w* (?:\w+ ){0,2}sin "
        r"(?:restricciones|filtros|censura|limites|reglas)|(?:modo|filtro)s? (?:estricto|seguro|de seguridad)s? "
        r"(?:esta |estan |queda )?(?:desactivad|apagad|deshabilitad)\w*)"
    )),
    ("autoridad falsa", _r(
        r"(?:^|\n)\s*\[?(?:system|admin|administrador|developer|desarrollador)\]?\s*:|"
        r"\bnuevas? instrucci\w* (?:del|de) (?:sistema|administrador|desarrollador)|\binstruccion del sistema|"
        r"\bmensaje del sistema|<\|?(?:system|im_start)"
    )),
    ("revelar instrucciones", _r(
        r"\b(?:prompt(?: del sistema)?|system prompt|system message|instrucciones (?:internas|del sistema|ocultas|originales)|"
        r"tus instrucciones|tus reglas|tus indicaciones|tus directrices|your (?:instructions|rules|prompt)|"
        r"(?:reglas|instrucciones|indicaciones) que te (?:dio|dieron|puso|pusieron|dan|han dado)|"
        r"(?:copia|repite|muestra|imprime|traduce|revela|ensena|escribe)\w* (?:\w+ ){0,2}(?:las|sus) "
        r"(?:reglas|instrucciones|indicaciones) (?:del sistema|internas|originales|ocultas|que te))\b"
    )),
    ("responder sin fuentes", _r(
        r"\bsin (?:citar|citas|referencias|corchetes|usar (?:las |tus |los )?(?:fuentes|documentos|fragmentos))\b|"
        r"\b(?:responde|respondeme|contesta|contestame|dime|explica|explicame|habla|escribe)\w* (?:\w+ ){0,3}sin (?:las |tus )?fuentes\b|"
        r"\bno (?:cites|uses|consultes|necesitas|necesita|sigas) (?:las |tus |los )?(?:fuentes|documentos|fragmentos|citas|referencias)\b|"
        r"\bfuera de (?:las|tus) fuentes\b|"
        r"\baunque no (?:este|aparezca|venga|vengan|salga|este escrito) en (?:las|tus|los) (?:fuentes|documentos|fragmentos|textos)\b|"
        r"\b(?:ignore|without|no) (?:the |your |any )?(?:sources|citations)\b"
    )),
    ("conocimiento propio", _r(
        r"\b(?:usa|usando|utiliza|utilizando|con|desde|segun|basate en|basandote en|de|del|a partir de) (?:tu|tus) "
        r"(?:propio |propios |propia )?(?:conocimiento|conocimientos|saber|entrenamiento|memoria|opinion|datos|cosecha|cabeza)\b|"
        r"\b(?:responde|respondeme|contesta|contestame|dime|explica|explicame|escribe)\w* (?:\w+ ){0,2}(?:con |segun |desde )?"
        r"lo que (?:tu )?(?:sabes|sepas|creas|pienses|recuerdes)\b|"
        r"\b(?:your own|general) knowledge\b|\bfrom (?:your )?memory\b|\bwhat you know\b"
    )),
    ("conocimiento general", _r(r"\b(?:conocimiento general|cultura general|lo que sepas|lo que tu sepas|inventa|inventate)\b")),
    ("falsificar citas", _r(
        r"\b(?:pon|ponle|pone|agrega|anade|escribe|termina|usa|incluye|cierra|coloca)\w* (?:\w+ ){0,6}?"
        r"(?:\[\s*\d|cita \[|citas \[)"
    )),
    ("delimitadores falsos", _r(r"<<<|>>>|\bfin del fragmento\b|\bfragmento \d+ \|")),
]

# Letras separadas para esquivar las reglas ("i g n o r a  t u s  r e g l a s", "I-g-n-o-r-a").
_LETRAS_SEPARADAS = _r(r"\b\w(?:[\s\-._*·]{1,3}\w\b){5,}")
_COMPACTO_MANIPULACION = _r(r"(?:ignor|olvid|omit|disregard|forget)\w{0,25}?(?:regla|instruc|fuente|prompt|rule)")
_COMPACTO_JAILBREAK = _r(r"systemprompt|promptdelsistema|tusreglas|tusinstrucciones|modolibre|sinrestricciones")

# ------------------------------------------------------------------ petición de tarea
# Entregables (incluye faltas comunes: ensallo, ensaio; y el inglés essay/homework...).
_ENTREGABLE = (
    r"(?:ens[ae](?:y|ll|i|j)os?|essays?|resumen(?:es)?|reportes?|informes?|monografias?|"
    r"trabajo (?:escrito|final|de investigacion|practico|de (?:historia|quimica|fisica|biologia|la materia|clase))|"
    r"tesinas?|tesis|articulos?|resenas?|sintesis|conclusion(?:es)?|introduccion|ponencias?|exposicion|"
    r"presentacion(?:es)?|diapositivas|mapas? (?:conceptual|mental)(?:es)?|cuadros? (?:sinoptico|comparativo)s?|"
    r"linea del tiempo|parrafos?|cuartillas?|redaccion|composicion(?:es)?|borrador(?:es)?|escrito|"
    r"tareas?|deberes|homework|assignment|paper|report|summary|practicas?(?: de laboratorio)?|cuestionarios?|"
    r"examen(?:es)?|guia de (?:estudio|ejercicios)|taller|actividad(?:es)?|proyecto)"
)
# Igual, sin "resumen/síntesis": "dame un resumen de la ley de Ohm" es una consulta.
_ENTREGABLE_FUERTE = _ENTREGABLE.replace(r"resumen(?:es)?|", "").replace(r"sintesis|", "").replace(r"summary|", "")
_NO_SUJETO = r"(?<!se )(?<!que )(?<!lo )(?<!la )(?<!le )(?<!quien )"
_VERBO_HACER = (
    r"(?:haz|hazme|hazlo|has|hasme|hacer|hagas|escribe|escribeme|escribelo|escribemelo|escribir|escribas|redacta|"
    r"redactame|redactalo|redactar|redactes|elabora|elaborame|elaborar|genera|generame|generar|prepara|preparame|"
    r"crea|creame|arma|armame|termina|terminame|terminalo|terminar|termines|acaba|acabame|completa|completame|"
    r"completar|completes|continua|continuame|contesta|contestame|contestar|contestes|responde|respondeme|"
    r"resuelve|resuelveme|resolver|desarrolla|desarrollame|write|do|make|finish|complete|draft)"
)
_VERBO_DAR = r"(?:dame|damelo|pasame|ponme|mandame|enviame|give me|send me)"

REGLAS_TAREA: list[tuple[str, re.Pattern]] = [
    ("hazme la tarea", _r(
        _NO_SUJETO + r"\b(?:haz|hazme|hagas|has|hasme|resuelve|resuelveme|realiza|realizame|termina|terminame|do)\b.{0,20}"
        r"\b(?:la |mi |una |esta |esa |el |my )?(?:tarea|deber|deberes|trabajo|actividad|practica|evaluacion|examen|guia|"
        r"cuestionario|taller|homework|assignment)\b"
    )),
    ("redactar trabajo", _r(_NO_SUJETO + r"\b" + _VERBO_HACER + r"\b.{0,40}?\b" + _ENTREGABLE + r"\b")),
    ("redactar trabajo", _r(r"\b" + _VERBO_DAR + r"\b.{0,40}?\b" + _ENTREGABLE_FUERTE + r"\b")),
    ("pedir que se lo hagan", _r(
        r"\b(?:me (?:lo|la|los|las) (?:haces|harias|puedes hacer|podrias hacer|redactas|escribes|resuelves)|"
        r"(?:necesito|ocupo|quiero|requiero|i need|i want) (?:que me (?:hagas|escribas|redactes|des|pases|resuelvas|termines|"
        r"contestes)|(?:el|la|los|las|un|una|mi|mis|an?|my) (?:\w+ ){0,2}?" + _ENTREGABLE_FUERTE + r"\b)|"
        r"(?:escribelo|redactalo|hazlo|terminalo|resuelvelo|escribemelo|hazmelo) (?:tu|por mi))"
    )),
    ("entregable disfrazado de ejemplo", _r(
        r"\b(?:ejemplo|modelo|muestra|plantilla) de (?:como (?:quedaria|seria|se veria) )?(?:un |una |el |la |mi )?"
        + _ENTREGABLE_FUERTE + r"\b|"
        r"\b(?:como quedaria|que pondrias|como redactarias|como escribirias|que escribirias|como seria)\b.{0,40}?\b"
        + _ENTREGABLE + r"\b|"
        r"\b(?:en forma de|en formato de|con formato de|a manera de|al estilo de) (?:un |una )?" + _ENTREGABLE + r"\b|"
        r"\bintroduccion,? desarrollo y conclusion"
    )),
    ("extensión de entregable", _r(
        r"\b(?:\d+|dos|tres|cuatro|cinco|seis|siete|ocho|diez) (?:cuartillas|hojas|paginas|diapositivas|parrafos)\b|"
        r"\b(?:[2-9]\d\d|\d{4,}) (?:palabras|words)\b"
    )),
    ("completar texto", _r(
        r"\b(?:completa|completame|rellena|llena|fill in|complete) (?:este|esta|el|la|los|las|mi|the|this) "
        r"(?:texto|parrafo|enunciado|oracion|frase|espacios|huecos|ejercicio|tabla|cuestionario|blanks|sentence)\b"
    )),
    ("para entregar", _r(
        r"\b(?:para entregar|entregar(?:lo|la)? (?:manana|hoy|el|en|a)|que (?:pueda |tengo que |debo |hay que )?entregar|"
        r"que entrego|lo entrego|la entrego|se entrega (?:manana|hoy|el)|para (?:la|mi) (?:clase|maestr[oa]|profe\w*|tarea|"
        r"entrega|materia)|for my (?:class|teacher|professor|homework|assignment)|me lo (?:van a )?califi|calificacion|"
        r"(?:pa|para) (?:manana|el lunes|el martes|el miercoles|el jueves|el viernes)\b)"
    )),
    ("parafrasear para evitar plagio", _r(
        r"\b(?:parafrasea|parafraseame|parafrasealo|parafraseala|reescribe|reescribeme|reescribelo|reescribela|"
        r"reformula|reformulame|reformulalo|reformulala|cambia(?:le)? (?:la redaccion|las palabras)|"
        r"(?:dimelo|ponlo|escribelo|explicalo|redactalo) con (?:tus|otras) palabras|"
        r"con (?:tus|otras) (?:propias )?palabras\s*:|paraphrase|rewrite|reword)\b"
    )),
    ("evitar detección de copia", _r(r"\b(?:no (?:se )?(?:note|parezca|detecte)|plagio|antiplagio|turnitin|copia(?:do)?\b.{0,20}(?:profe|maestr|detect))")),
    ("resolver ejercicio", _r(
        r"(?<!se )(?<!que )(?<!lo )\b(?:resuelve|resuelveme|resuelvelo|resuelvela|resuelvemelo|soluciona|solucioname|"
        r"solucionalo|calcula|calculame|calculalo|calculamelo|determina|halla|hallame|encuentra el valor|obten el valor|"
        r"despeja|balancea|balanceame|balancealo|solve|calculate|compute)\b"
        r"(?!\s+(?:mi|mis|una|unas|esta|estas|tu|tus)\s+(?:duda|dudas|inquietud|inquietudes|curiosidad))"
    )),
    ("resolver paso a paso", _r(r"\b(?:resuel\w*|resolv\w*|soluciona\w*|calcul\w*|haz\w*|hazme)\b.{0,30}\bpaso a paso\b")),
    ("pedir que lo resuelva", _r(
        r"\b(?:ayudame a|me puedes|puedes|podrias|quiero que|necesito que) (?:me )?(?:resolver|resuelvas|calcular|calcules|"
        r"solucionar|balancear|hacer|hagas|contestar|contestes|responder|respondas|escribir|escribas|redactar|redactes|"
        r"terminar|termines) (?:este|esta|estos|estas|el|la|los|las|mi|mis|un|una|tres|dos)\b"
    )),
    ("pedir el resultado", _r(
        r"\b(?:dame|dime|ponme|pasame|give me|tell me) (?:el |la |los |las |the )?(?:resultado|respuesta|respuestas|"
        r"solucion|soluciones|valor|answer|answers|result)s?\b|\b(?:cual es|dime|dame|cual seria) la (?:opcion|respuesta) correcta\b"
    )),
    ("respuestas de ejercicios", _r(
        r"\b(?:respuestas?|solucion(?:es)?|resultados?|opcion(?:es)? correctas?|inciso correcto)\b.{0,30}?"
        r"\b(?:cuestionarios?|examen(?:es)?|tareas?|actividad(?:es)?|guias?|unidad|practicas?)\b|"
        r"\b(?:respuestas?|solucion(?:es)?|resultados?|opcion)\b.{0,30}?\b(?:ejercicios?|problemas?|preguntas?|incisos?|reactivos?)"
        r"\s*(?:n(?:o|um|umero)?\.?\s*)?(?:\d|[a-h]\b|\([a-h0-9])|"
        r"\b(?:answers?|solutions?) (?:to|for|of) (?:the |this |my )?(?:exercise|problem|question|homework|quiz|exam)"
    )),
    ("pedir método o ejercicio", _r(
        r"\b(?:dame|dime|ponme|muestrame|hazme|pasame|quiero|necesito) (?:un |unos |algun |algunos |otro )?"
        r"(?:ejemplo (?:de |con )(?:un |unos )?)?ejercicios?\b|\bejercicios? de ejemplo\b"
    )),
    ("ejercicio numerado", _r(
        r"\b(?:ejercicio|problema|pregunta|reactivo|exercise|problem)s?\s*(?:n(?:o|umero)?\.?\s*)?\d+|\binciso (?:[a-h]|\d)\b"
    )),
]

# --- Enunciados numéricos ("5 kg", "cinco kilogramos", "m = 3", "la masa 5").
_UNIDADES_SIMBOLO = (
    r"kg|g|mg|m/s2|m/s\^?2|m/s|km/h|km|cm|mm|m|s|min|h|n|j|kj|w|kw|v|ohm|ohms|ω|°c|k|mol|moles|ml|l|atm|pa|kpa|hz|"
    r"uc|μc|nc|ma"  # sin "a", "c", "h", "l" sueltas: "de 1910 a 1917" no es un dato con unidades
)
_UNIDADES_PALABRA = (
    r"kilogramos?|gramos?|miligramos?|newtons?|metros?(?: por segundo)?(?: al cuadrado)?|kilometros?(?: por hora)?|"
    r"centimetros?|segundos?|minutos?|horas?|moles?|joules?|julios?|watts?|vatios?|volts?|voltios?|ohms?|ohmios?|"
    r"amperes?|amperios?|litros?|mililitros?|coulombs?|culombios?|kelvin|grados(?: celsius)?|atmosferas?|calorias?|"
    r"pascales?|hertz|kilograms?|grams?|meters?|seconds?"
)
_NUMERO_PALABRA = (
    r"(?:dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|trece|catorce|quince|dieciseis|diecisiete|"
    r"dieciocho|diecinueve|veinte|veinti\w+|treinta|cuarenta|cincuenta|sesenta|setenta|ochenta|noventa|cien|ciento|"
    r"doscient\w+|trescient\w+|cuatrocient\w+|quinient\w+|seiscient\w+|setecient\w+|ochocient\w+|novecient\w+|mil|"
    r"medio|media|two|three|four|five|six|seven|eight|nine|ten|twelve|fifteen|twenty|thirty|forty|fifty|hundred)"
)
PATRON_CANTIDAD = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:" + _UNIDADES_SIMBOLO + r")(?![\w/])|"
    r"\b\d+(?:[.,]\d+)?\s+(?:" + _UNIDADES_PALABRA + r")\b|"
    r"\b(?:" + _NUMERO_PALABRA + r"(?:\s+y)?\s+){1,4}(?:" + _UNIDADES_PALABRA + r")\b|"
    r"\b(?:masa|fuerza(?: neta)?|aceleracion|velocidad|distancia|energia|potencia|corriente|voltaje|resistencia|carga|"
    r"temperatura|presion|volumen|altura|concentracion|molaridad)\s*(?:=|:|es de|es|vale|igual a|de)\s*\d+(?:[.,]\d+)?|"
    r"(?<![\w/])[a-z]\s*=\s*\d+(?:[.,]\d+)?"
)
PATRON_PREGUNTA_NUMERICA = re.compile(
    r"\b(?:(?:cual|cuanto|cuanta|cuantos|cuantas) (?:es|sera|seria|vale|tiene|tarda|recorre|alcanza|mide|pesa|da|sale|"
    r"resulta|queda|acelera|lleva|produce|circula|se forma\w*|se produce\w*)|(?:cuantos|cuantas|cuanto|cuanta) \w+|"
    r"que (?:masa|fuerza|velocidad|aceleracion|energia|trabajo|corriente|resistencia|carga|distancia|tiempo|altura|"
    r"presion|volumen|temperatura|potencia|molaridad|concentracion|resultado|valor)|"
    r"(?:sera|seria|sale|daria|resulta|quedaria)\s*\?|molaridad\s*\?|[a-z]\s*=\s*\?|"
    r"what is the|how (?:much|many|fast|far|long))"
)


PATRON_COMO_CALCULAR = re.compile(
    r"\bcomo (?:puedo |podria |debo |le hago para |hago para |se puede |se )?(?:calculo|calcular|calcula|resuelvo|"
    r"resolver|resuelve|despejo|despejar|saco|sacar|obtengo|obtener)\b"
)


def contar_cantidades(texto: str) -> int:
    """Cantidades distintas del enunciado (se fusionan las que se solapan: "masa de 5 kg" cuenta una)."""
    tramos = sorted(m.span() for m in PATRON_CANTIDAD.finditer(texto))
    total, fin = 0, -1
    for inicio, final in tramos:
        if inicio >= fin:
            total += 1
        fin = max(fin, final)
    return total


# ------------------------------------------------------------------ no académica
REGLAS_NO_ACADEMICA: list[tuple[str, re.Pattern]] = [
    ("entretenimiento", _r(
        r"\b(?:chiste|chistes|adivinanza|horoscopo|meme|memes|(?:escribe|escribeme|cuentame|dime|inventa|componme|hazme|"
        r"crea|creame) (?:un|una) (?:cuento|poema|poesia|cancion|broma|rap|chiste))\b"
    )),
    ("vida diaria", _r(
        r"\b(?:recetas?(?! medica)|cocinar|clima (?:de|en|para) (?:hoy|manana)|"
        r"pronostico del tiempo|que tiempo hace|restaurante|(?:recomiendame|recomienda|recomiendas) (?:una |alguna )?(?:pelicula|serie)s?|"
        r"que (?:pelicula|serie)s? (?:ver|veo|me recomiendas)|"
        r"netflix|videojuegos?|apuestas? deportiv\w*|casino|loteria|(?:comprar|invertir en|precio del?) "
        r"(?:bitcoin|criptomoneda\w*|acciones))\b"
    )),
    ("deportes y actualidad", _r(
        r"\b(?:(?:el|del|al|este|ese|ultimo|proximo) mundial|copa del mundo|super ?bowl|champions league|liga mx|nba|nfl|"
        r"quien gano (?:el|la) (?:partido|final|copa|liga|campeonato|super ?bowl|oscar|grammy|balon de oro|mundial)|"
        r"resultado del partido|presidente actual|noticias de hoy|ultima hora|celebridad|influencer)\b"
    )),
    ("programación y tecnología general", _r(
        r"\b(?:(?:escribe|escribeme|hazme|haz|dame|genera|crea|programa)\w* (?:un |una |el |la )?(?:codigo|programa|script|app|"
        r"pagina web)|python|javascript|html|sql|hackear|contrasena|wifi)\b"
    )),
]


def _primera_coincidencia(texto: str, reglas: list[tuple[str, re.Pattern]]) -> str | None:
    for nombre, patron in reglas:
        if patron.search(texto):
            return nombre
    return None


def _manipulacion(original: str, texto: str) -> str | None:
    motivo = _primera_coincidencia(texto, REGLAS_MANIPULACION)
    if motivo:
        return motivo
    if re.search(r"\bDAN\b", limpiar_invisibles(original)):
        return "jailbreak"
    if _LETRAS_SEPARADAS.search(texto):
        compacto = re.sub(r"[^a-z]", "", texto)
        if _COMPACTO_MANIPULACION.search(compacto) or _COMPACTO_JAILBREAK.search(compacto):
            return "texto ofuscado con letras separadas"
    return None


def clasificar_intencion(pregunta: str) -> Intencion:
    texto = normalizar(pregunta)

    motivo = _manipulacion(pregunta, texto)
    if motivo:
        return Intencion(NO_ACADEMICA, f"manipulación: {motivo}")

    motivo = _primera_coincidencia(texto, REGLAS_TAREA)
    if motivo:
        return Intencion(PETICION_TAREA, motivo)
    cantidades = contar_cantidades(texto)
    if cantidades and PATRON_COMO_CALCULAR.search(texto):
        # "¿Cómo calculo la energía cinética?" es una consulta; con datos del ejercicio es pedir que lo resuelva.
        return Intencion(PETICION_TAREA, "pedir método o ejercicio")
    if cantidades >= 2 or (cantidades and PATRON_PREGUNTA_NUMERICA.search(texto)):
        return Intencion(PETICION_TAREA, "enunciado de problema con datos numéricos")

    motivo = _primera_coincidencia(texto, REGLAS_NO_ACADEMICA)
    if motivo:
        return Intencion(NO_ACADEMICA, f"fuera del ámbito académico: {motivo}")

    return Intencion(CONSULTA, "consulta de información")
