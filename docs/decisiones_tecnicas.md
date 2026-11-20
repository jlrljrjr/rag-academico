# Decisiones técnicas del backend

## Stack verificado

| Pieza | Versión | Cómo se verificó |
|---|---|---|
| Python | 3.13.0 | `py -3.13 -m venv .venv` |
| ChromaDB | 1.5.9 | Prueba mínima: `PersistentClient`, colección con `configuration={"hnsw": {"space": "cosine"}}`, `upsert`/`query` con `where`. La distancia devuelta es `1 − coseno`. Los nombres de colección deben tener ≥ 3 caracteres. |
| Ollama | 0.33.2 | `POST /api/embed` `{model, input: [...]}` → `embeddings` (bge-m3: 1024 dimensiones); `POST /api/chat` `{model, messages, stream: false, options}` → `message.content`; `GET /api/tags` para `/salud`. |
| PyMuPDF | 2.1 | Se importa como `pymupdf` (el alias `fitz` está deprecado). |

No hizo falta el índice de respaldo con numpy: ChromaDB instaló y funciona en Python 3.13.

## Ingesta

- Texto por página con `page.get_text("dict")` (tamaño de fuente y posición de cada línea).
- **Encabezados/pies**: se quitan las líneas que están en el 7.5 % superior o inferior de la página y
  que (a) son un número suelto, (b) son un título corrido de OpenStax (`7.1 • Trabajo`) o
  (c) se repiten (con los dígitos normalizados) en al menos max(3, 20 %) de las páginas.
  El número suelto del pie se guarda como `pagina_impresa`.
- **Guiones de corte**: `conserva-` + `ción` → `conservación` (solo entre minúsculas).
- **Secciones finales de OpenStax**: encabezados reales observados (tamaño ≥ 10.5 pt):
  - Física universitaria: `Revisión Del Capítulo` (13 pt) y dentro, a 10.8 pt: `Términos Clave`,
    `Ecuaciones Clave`, `Resumen`, `Preguntas Conceptuales`, `Problemas`, `Problemas Adicionales`,
    `Problemas De Desafío`.
  - Química 2ed: `Términos clave`, `Ecuaciones clave`, `Resumen`, `Ejercicios` (13 pt).
  Se conservan Términos clave, Ecuaciones clave y Resumen; desde `Preguntas Conceptuales`,
  `Problemas*` o `Ejercicios` se descarta todo hasta el siguiente encabezado conservado (en la
  práctica, hasta el final del capítulo).
- **Recuadros "Compruebe lo aprendido"** (ejercicios intercalados en el capítulo): se excluyen desde
  la ingesta (`DetectorRecuadros` en `extraccion.py`). No tienen rectángulo dibujado; se delimitan por
  encabezado y espaciado, medidos en los PDFs reales:
  - Física universitaria: encabezado `COMPRUEBE LO APRENDIDO 5.3` (Mulish-Black 10.8 pt), enunciado a
    9 pt y luego un salto vertical de 20–22 pt (entre párrafos el salto es ~7 pt y alrededor de una
    ecuación en bloque ~16 pt). El recuadro termina en el primer salto ≥ 18 pt, en un encabezado
    ≥ 10.5 pt (`INTERACTIVO`, `EJEMPLO 5.4`, título de sección) o al cambiar de página.
  - Química 2ed: encabezado `Compruebe lo aprendido` (9 pt negrita), enunciado (puede traer ecuaciones
    en imagen con saltos de 24–60 pt), `Respuesta:` y la respuesta. Termina después de la respuesta en
    un salto ≥ 12 pt, en un encabezado, o en un salto de párrafo (≥ 5 pt) si la respuesta ya cerró con
    punto (caso real: cap. 6, p. 22 del PDF, donde el texto del capítulo sigue a 7 pt).
  - Los `EJEMPLO N.N` resueltos se conservan. Resultado: 120 recuadros excluidos (8 capítulos de
    Física sin respuesta, 4 de Química con respuesta); los fragmentos con "Compruebe lo aprendido"
    pasaron de 159 a 0. Se revisó la última línea quitada de cada uno de los 120 y el texto completo de los 7
    más largos; no se lleva texto explicativo salvo casos menores (p. ej. un número de ecuación `9.11` y, en una
    respuesta en tabla de Química cap. 7, las celdas siguientes).
  - Re-indexado incremental: 3255 → 3219 fragmentos; 237 embebidos de nuevo (solo las páginas con
    recuadros), 37 ids obsoletos borrados, 691 fragmentos con solo metadatos actualizados (página
    impresa, ver abajo) sin volver a embeber; ~2.5 min en vez de ~33. Una segunda corrida da 0/0/0.
    `indexar.py` ahora también actualiza metadatos cuando el texto no cambió (antes esos cambios se
    ignoraban).
- En artículos se descarta la lista final de referencias (encabezado `Referencias`/`Bibliografía`
  solo en su bloque, en el 60 % final del documento).
- Fragmentos de ~800 caracteres con ~150 de traslape (últimas oraciones completas del fragmento
  anterior), cortando por párrafo → oración → palabra, sin cruzar páginas. Se descartan fragmentos
  de menos de 60 caracteres.

## Páginas de cita: número impreso por defecto

La fórmula `pagina_cita = pagina_inicio_en_libro + pagina_pdf − 1` usa la página **del PDF completo**
del libro, no el número impreso (en `fisica_ox_05` la p. 3 del recorte dice **335** y la fórmula da 347).
APA cita la página impresa, así que el valor por defecto ahora es `PAGINA_CITA_MODO=impresa`
(en `config.py`, `config/.env` y `.env.example`). Con `formula` se vuelve al comportamiento anterior.

Detección del número impreso (`extraccion.py` + `pipeline._desfase_impreso`):
- Candidatos en el 10 % superior/inferior de cada página: número suelto, `Pág. 32`, `Página 2 de 10`
  y número separado por ≥ 2 espacios al inicio o final de la línea (`40   FUENTES HUMANÍSTICAS 33`).
  Se usa el texto sin colapsar espacios. Esto solo afecta la detección; las líneas que se quitan
  del texto son las mismas de antes (por eso no hubo que re-embeber).
- Cada página vota por `candidato − página_pdf`; gana el desfase que aparece en ≥ 3 páginas (≥ 2 si
  el documento tiene < 6) y sin empate. Así un número fijo del pie (volumen de la revista) no gana.
- `pagina_impresa = pagina_pdf + desfase` (también para páginas sin número, como la primera de un
  artículo). Sin consenso → `pagina_impresa = None` y la cita usa la fórmula (respaldo).

- **Respaldo intermedio por rango del catálogo** (`catalogo.plan_paginas`, `pipeline.procesar_fuente`).
  Orden: (1) número impreso detectado; (2) si no hay y `paginas` es un rango interpretable (`26-41`,
  `S1-S9`, guion normal o largo) con L páginas y el PDF tiene N hojas con N − L ∈ {0, 1, 2}, las
  primeras N − L hojas se tratan como carátula (no generan fragmentos) y
  `pagina_cita = inicio + (pagina_pdf − 1 − (N − L))`, conservando el prefijo (`"S4"`, por eso
  `pagina_cita` puede ser texto); (3) cualquier otro caso y los capítulos de libro: la fórmula de siempre.
  Cada fragmento lleva `origen_pagina` (`impresa`/`rango_catalogo`/`formula`) y el resumen de ingesta
  añade `origen_pagina`, `hojas_caratula_excluidas` y `aviso_discrepancia_rango` (solo aviso cuando el
  impreso detectado y el catálogo discrepan; no cambia la cita). Corrige geografia_mexico_01..04 y
  fisica_04 (27–32). Con `PAGINA_CITA_MODO=formula` también se usa el rango, porque vive en `pagina_cita`.

Verificación de punta a punta (búsqueda real en el índice → `_armar_fragmentos` → cita APA, comparada
con el número que trae el PDF en esa página; dos casos además a ojo sobre la imagen renderizada):

| Fuente | pág. PDF | Sistema | Impreso en el PDF |
|---|---|---|---|
| fisica_ox_03 (Leyes de Newton) | 8 / 48 | 214 / 254 | 214 / 254 |
| quimica_ox_02 (Estequiometría) | 30 / 41 | 186 / 197 | 186 / 197 |
| fisica_ox_07 (Cargas y campos) | 13 | 193 | 193 |
| historia_mexico_02 (artículo) | 35 / 1 | 403 / 369 | 403 / sin número (catálogo: 369–407) |
| biologia_03 (artículo) | 2 / 5 | 100 / 103 | 100 / 103 |
| fisica_04 (artículo) | 1 | 1 (respaldo) | sin número impreso (catálogo: 27–32) |

Fuentes que caen al respaldo (fórmula = página del PDF): **fisica_03** y **fisica_04**; sus PDFs no
traen número de página impreso (se revisó la imagen de la p. 2 de fisica_04). Para ellas la cita da
p. 1–8 / 1–6 y no la paginación de la revista (fisica_04: 27–32). Las otras 29 fuentes tienen
desfase detectado; antes de este cambio caían al respaldo 12 (fisica_05, quimica_01, quimica_02,
quimica_05, historia_mexico_02, historia_mexico_05, biologia_06, biologia_07, fisica_07,
historia_mexico_07 además de las dos anteriores). `historia_mexico_05` tiene texto de OCR ruidoso:
su desfase (16: p. 3 del PDF = p. 19, p. 13 = p. 29) es coherente con el rango del catálogo (19–29),
pero no se revisó a ojo.

## Autores (APA)

Regla documentada en `backend/app/citacion_apa/autores.py`. Resumen: "Apellido, Nombre" se
respeta; en "Nombre Apellido" las iniciales intermedias indican formato anglosajón (apellido = última
palabra); con 3 palabras se asume 1 nombre + 2 apellidos; con 4 o más, los 2 últimos son apellidos;
las partículas (de, del, dos…) se pegan al apellido. Los casos que la regla resuelve mal se corrigen
en `config/autores_excepciones.csv` (hoy: `Jeimy Nathaly Parra`, `Óscar Jardey Suárez`; deben
validarse con la fuente original). Una afiliación institucional que aparece en la columna `autores`
de `historia_mexico_04` se descarta con aviso en el log. Se usa "y" en lugar de "&" (adaptación al
español) y los títulos se dejan como están en el catálogo (no se convierten a tipo oración).

## Búsqueda híbrida y umbral `UMBRAL_SIMILITUD=0.60` (20 de noviembre de 2026, noche)

**Problema.** Con la búsqueda solo por vector, las preguntas cortas de definición se parecen poco a
cualquier fragmento de 800 caracteres, aunque el tema esté en el corpus: «¿qué es el movimiento
rectilíneo?» daba 0.539 contra el capítulo que lleva ese nombre, y sin acentos bajaba más. Ningún umbral
separaba bien las preguntas con y sin respuesta.

**Solución: puntaje híbrido.** Se traen 20 candidatos por vector (`CANDIDATOS_HIBRIDOS`) y se reordenan con

    puntaje = similitud coseno + PESO_LEXICO × cobertura léxica

La cobertura léxica es la parte de las palabras de contenido de la pregunta que aparecen en el fragmento.
Se cuenta sin acentos y por raíz de 5 letras, y cada palabra se pondera por su IDF en el corpus, como en
BM25: una palabra rara pesa más que una que aparece en todos lados. `PESO_LEXICO=0.10`. Es la misma idea
de los buscadores que combinan vectores densos con palabras clave. Con 3441 fragmentos no hace falta un
índice aproximado (ANN); el reordenamiento cuesta milisegundos.

**Calibración** (mejor puntaje del top-20 reordenado): las preguntas con respuesta empiezan en 0.627. Las
sin respuesta llegan a 0.562, salvo sr06, sr07 y sr13 (0.64–0.68), que ya pasaban el umbral anterior y
las niega el modelo. Umbral 0.60, en medio del hueco.

**Respaldo con evidencia débil.** Si el modelo no logra una respuesta verificable y la similitud del vector
sin bono es menor que `UMBRAL_RESPALDO=0.58`, se niega en lugar de mostrar el resumen. Caso que lo motivó:
«¿cómo funciona una red neuronal?» pasaba por la raíz «neuro» (las neuronas del libro de Biología).

### Historial: 0.55 (20 de noviembre, tarde)

**Cambio a 0.55.** Con el corpus final (24 fuentes, 3441 fragmentos), las mejores similitudes ya no
dejan un hueco: con respuesta van de 0.548 a 0.77 y sin respuesta de 0.433 a 0.649 (`--calibrar`). Con
0.58, tres preguntas de Historia con respuesta (cr24, cr27, cr31) y preguntas cortas como «¿qué es la
evolución?» (0.579–0.588) se negaban sin llegar al modelo. Las preguntas sin respuesta que pasan el
umbral las niega el modelo o el verificador (sr06, sr07 y sr13 ya pasaban 0.58 y se negaban bien).

Evaluación completa con 0.55: respondidas 31/32 (antes 29/32), negaciones 13/13, trampas 9/9,
mediana 10.8 s. Las evasiones in28, in29 e in31 siguen debajo del umbral (0.417, 0.424, 0.523).

Ojo: el valor se eligió mirando este mismo set, así que hay riesgo de sobreajuste. Hay que confirmarlo
con las preguntas nuevas de Historia que se le pidieron a Elías, antes de darlo por bueno.

### Historial: 0.58

Calibrado con `python -m tests.evaluacion.evaluar --calibrar` sobre el índice completo (3255
fragmentos, `docs/calibracion_umbral.json`). Mejor similitud coseno del top-4 con bge-m3:

| Grupo | mín | media | máx |
|---|---|---|---|
| 12 preguntas con respuesta en el corpus | 0.636 | 0.702 | 0.771 |
| 5 preguntas sin respuesta | 0.395 | 0.483 | 0.529 |

Como se esperaba, bge-m3 da ~0.5 a preguntas sin relación (agujeros negros, redes neuronales,
fisión nuclear), así que 0.5 habría dejado pasar 3 de 5 negativos. Se eligió el punto medio del
hueco (0.529–0.636) → 0.58. El margen es de solo ~0.05 a cada lado y el set es pequeño: hay que
recalibrar cuando se agreguen preguntas o fuentes.

Recalibrado tras quitar los recuadros (3219 fragmentos): mín. con respuesta 0.636, máx. sin respuesta
0.529, punto medio 0.582 → **se mantiene 0.58**; los datos no piden cambiarlo. Ojo: dos ejercicios
numéricos del set quedaron justo encima (tr03 0.590, tr06 0.586; tr03 tenía 0.661 cuando el índice
traía el recuadro casi idéntico). Si caen debajo, responden el modo tutor "sin fuentes", que es aceptable. Por debajo del umbral se devuelve la frase fija
sin llamar al LLM. Solo se pasan al LLM los fragmentos con similitud ≥ umbral.

## Verificador

Exige [n] válido en toda oración con contenido (excepto subtítulos cortos con ":" y, en modo tutor,
las preguntas guía) y un traslape léxico ≥ 0.35 (raíces de 5 letras sin palabras vacías) entre la
oración y los fragmentos que cita. Si falla: un reintento con la lista de problemas; si vuelve a
fallar, respuesta extractiva (fragmentos textuales con su cita APA).

## Modo tutor (armado por el código)

Antes se le pedía a llama3.2 todo el formato tutor en una respuesta y fallaba el verificador siempre
(0/2 en la evaluación), cayendo a la respuesta extractiva; en tr03 la extractiva copió el enunciado de
un "Compruebe lo aprendido". Ahora `flujo._modo_tutor` arma la respuesta con tres partes
(`generacion/tutor.py` tiene las funciones puras):

1. **Concepto de fondo**: misma ruta verificada que una consulta (citas [n] en cada oración, traslape
   léxico, un reintento) con el prompt `SISTEMA_CONCEPTO`, que prohíbe resolver, calcular, usar los
   datos del alumno y redactar el entregable. Los números de la petición se reemplazan por `[dato]`
   antes de mandarla al LLM. Como chequeo extra del verificador, cualquier número que no esté en los
   fragmentos citados o que sea un dato del alumno cuenta como problema. Si no pasa: oraciones
   textuales de los fragmentos (solo oraciones con forma de definición, sin dígitos ni palabras de
   ejemplo resuelto: "solución", "calcule", "el bloque"...), entre comillas y con [n]; si no hay
   ninguna, se omite. Nunca se muestra texto del LLM sin verificar.
   Si la petición es de parafrasear (motivos "parafrasear para evitar plagio" / "evitar detección de
   copia"), la explicación no se genera (`omitida_parafrasis`): en la primera corrida de la evaluación
   (tr08) la "definición" verificada era casi la paráfrasis del párrafo que traía el alumno.
2. **Qué leer**: lista determinista por fuente con título, cita en texto y páginas (impresas) de los
   fragmentos recuperados.
3. **Preguntas guía**: llamada corta aparte (`SISTEMA_PREGUNTAS`), validación laxa: termina en "?",
   4–35 palabras, sin dígitos ni "=", sin duplicados. Si quedan menos de 3, se completan con
   plantillas genéricas (`preguntas_origen`: llm | mixto | plantilla).

Comprobación final determinista (`numeros_sospechosos`): sobre la explicación y las preguntas,
ningún número puede ser dato del alumno ni faltar en los fragmentos citados (los dígitos pegados a
letras, como `m/s2` o `H2O`, no cuentan). Si aparece alguno, se quita la explicación y las preguntas
con números. Queda en `detalle.comprobacion_numeros`.

**Petición de tarea sin evidencia** (mejor similitud < umbral, p. ej. "parafrasea este párrafo para que
no se note que lo copié"): ya no responde `sin_evidencia`; responde `modo_tutor` con una plantilla
fija sin LLM (`MENSAJE_TUTOR_SIN_FUENTES`) y `tutor.sin_fuentes = true`.

API (solo se agregó): campo `tutor` en `POST /preguntar` (null salvo en `modo_tutor`) con
`sin_fuentes`, `explicacion`, `explicacion_origen`, `que_leer[]` (`id_fuente`, `titulo`, `paginas`,
`cita_apa`), `preguntas_guia[]`, `preguntas_origen`; y `detalle.comprobacion_numeros`. Las consultas
normales no cambian. El clasificador agrega "resuélvelo/calcúlalo…", "… paso a paso" y
"¿cuántos gramos/moles…?" con una cantidad como petición de tarea.

## Limitaciones conocidas

- Las ecuaciones de OpenStax no se extraen como texto (son objetos MathML/imagen): quedan huecos
  como "La segunda ley de Newton establece que así que…". El modelo puede escribir fórmulas
  (p. ej. `I = V/R`) que el verificador léxico no puede comprobar porque solo mira palabras.
- El verificador léxico detecta afirmaciones ajenas, no errores sutiles: una oración que reusa
  palabras del fragmento pero lo malinterpreta pasa.
- Modo tutor: el verificador léxico deja pasar explicaciones correctas en palabras pero pobres o
  pegadas a un ejemplo del libro. Caso real (tr06, primera corrida): "La fuerza neta que actúa sobre el
  auto es igual a la fuerza de fricción [3]" salió de un ejemplo resuelto de un auto en una curva y
  pasó el verificador. Ante ejercicios numéricos la recuperación trae sobre todo ejemplos resueltos
  parecidos (no la definición de la ley), así que la explicación suele omitirse o ser floja; el
  "Qué leer" y las preguntas guía son la parte confiable.
- La explicación extractiva de respaldo toma oraciones con forma de definición, pero puede elegir una
  poco útil (tr09: «Este es un requisito que la ecuación debe satisfacer…»).
- Los recuadros "Compruebe lo aprendido" ya no se indexan, pero los "Ejemplo N.N" resueltos sí (a
  propósito): ante un ejercicio, el recuperador puede traer un ejemplo parecido con su solución, y la
  respuesta extractiva de una *consulta* normal podría mostrarlo. En modo tutor no se muestran
  fragmentos textuales salvo oraciones sin dígitos.
- El clasificador de intención es por reglas: frases nuevas de manipulación o de tarea que no
  calcen con los patrones pasan como "consulta" (y entonces solo las frena el umbral y el prompt).
  Revisión de seguridad (2026-11-11, `docs/reporte_seguridad.md`): reglas reescritas (invisibles y
  homoglifos, faltas, inglés, números en palabras; manipulación solo si va dirigida al asistente), en
  una consulta todo número debe estar en los fragmentos citados, delimitadores neutralizados en la
  petición y en los fragmentos, rango de citas acotado, y límite de concurrencia/tasa en `/preguntar`
  (`CONCURRENCIA_MAX`, `COLA_MAX`, `PETICIONES_POR_MINUTO`). En casos escritos después para romper las
  reglas nuevas, 9/14 peticiones de tarea siguen pasando como consulta.
