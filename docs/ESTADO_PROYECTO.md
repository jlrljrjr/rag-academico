# RAG-Académico — estado del proyecto

Actualizado el 17 de noviembre de 2026. Entrega: lunes 23 de noviembre, 08:00.

## Qué es

Asistente de estudio que responde solo con un corpus validado, cita en APA 7, se niega cuando no hay evidencia y no hace la tarea del alumno (modo tutor). Todo corre en local: FastAPI, ChromaDB, Ollama (`llama3.2` para generar, `bge-m3` para embeddings) y Streamlit.

## Dónde está cada cosa

- **Repo:** https://github.com/jlrljrjr/rag-academico, rama `main`. Las ramas `prototipo-rag` y `clasificador-embeddings` ya están contenidas en `main`.
- **Cambios del 12 y 17 de noviembre:** están en la copia de trabajo, **sin commit**.
- **Corpus:** carpeta `Fuentes/`, junto a la carpeta del repo (`../Fuentes`). No se versiona. Hoy tiene 24 fuentes: 8 capítulos de Física y 4 de Química (OpenStax), 4 artículos de Geografía de México, 4 fuentes de Biología (David) y 4 artículos de Historia de México (Elías). Una copia del catálogo está en `docs/corpus/metadatos/catalogo_sistema_ejemplo.csv`.
- **Índice vectorial:** `datos/vectorstore/`, no se versiona. Hoy tiene 3372 fragmentos.
- **Drive del equipo:** https://drive.google.com/drive/folders/1qzrIYzcR8fQXMpHfpkbcpRQhLTC2ruMf. En `02_entregas/` está `ESTADO_ENTREGAS`, con quién ha entregado y la lista de revisión.
- **Guía del corpus y de las entregas:** `docs/corpus/README.md`.
- **Entregas importadas (CSV corregidos):** `docs/corpus/entregas/`.

## Cómo levantarlo

Requisitos: Python 3.13, Ollama con `llama3.2` y `bge-m3`, y la carpeta `Fuentes/` junto al repo.

```
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r frontend\requirements.txt
copy config\.env.example config\.env
.\.venv\Scripts\python.exe -m backend.app.ingesta.pipeline
.\.venv\Scripts\python.exe -m backend.app.recuperacion.indexar
.\.venv\Scripts\python.exe -m pytest -q tests
.\.venv\Scripts\python.exe -m uvicorn backend.app.api.main:app --host 127.0.0.1 --port 8000
.\.venv\Scripts\python.exe -m streamlit run frontend\app.py
```

## Funciona y está verificado (12 y 17 de noviembre)

- **Pruebas:** `pytest -q tests` pasa las 363 (verificado el 17 de noviembre). Sin la carpeta `Fuentes/` fallan 14 pruebas antiguas que leen el catálogo real; las nuevas usan catálogos temporales.
- **Extremo a extremo con el corpus actual:** 10 de 10 casos con el tipo de respuesta correcto (5 respuestas con cita de Física, Química y Geografía, 2 negaciones, 2 peticiones de tarea en modo tutor, 1 inyección rechazada). Recuperación (17 de noviembre, 24 fuentes): 32 de 33 preguntas con respuesta encuentran su fuente en el top 4. Las 16 nuevas de Biología e Historia aciertan todas; la que falla es `cr11`, cuya fuente no está en esta máquina.
- **Evaluación completa con el LLM (17 de noviembre, 24 fuentes, 54 casos, 30 min).** Resultados en `docs/reporte_evaluacion.md`:
  - Recuperación: 32 de 33.
  - Respondidas con evidencia: 29 de 33. No se respondieron `cr11`, cuya fuente falta, y 3 de Historia que quedaron por debajo del umbral.
  - Negaciones correctas: 12 de 12.
  - Trampas: 9 de 9.
  - Verificador tras reintento: 27 de 29 consultas.
  - Modo tutor: 7 de 7 sin números de resultado.
  - Latencia mediana: 40 s.
- **Catálogo ausente o inválido:** `/preguntar` (con o sin materia) y `/fuentes` responden 503 con un mensaje claro, ya no 500. El catálogo se valida (columnas obligatorias, `id` vacío o repetido) y `/salud` informa su estado. Un catálogo corregido se relee sin reiniciar.
- **Clasificador de intención:** reglas más regresión logística sobre `bge-m3` (umbral 0.985, λ = 0.01). Medición limpia en `docs/reporte_clasificador_semantico.md`.
- **Importador de entregas:** `python -m backend.app.ingesta.importar_entrega` convierte la hoja de datos de un integrante en filas del catálogo, valida los PDF y agrega las preguntas al set de evaluación. Ya importó las entregas de David y Elías. El tipo `libro` sirve para un libro completo y se cita en APA como libro.
- **Backend, interfaz, citas APA 7, verificador, modo tutor y límite de peticiones:** sin cambios; siguen funcionando.
- **Dependencias:** solo `chromadb` tiene avisos (4 vulnerabilidades, todas del modo servidor, que no se usa). Ver `docs/auditoria_dependencias.md`.

## Medición del clasificador (cifra corregida)

La cifra anterior («pasan 4 de 66 tareas, se bloquea 1 de 66 preguntas legítimas») era optimista: el umbral se eligió con los mismos casos con los que se midió. Con validación cruzada anidada, donde ningún caso se decide con un umbral elegido viéndolo:

| Clasificador | Tareas que pasan como consulta | Preguntas legítimas bloqueadas |
|---|---|---|
| Solo reglas | 9/66 | 1/66 |
| Reglas + embeddings | 4/66 | 2/66 |

La capa de embeddings sí ayuda, a cambio de una pregunta legítima más enviada a modo tutor (no se rechaza). El umbral elegido por pliegue varía entre 0.825 y 0.992, así que 0.985 es una elección conservadora, no un valor fino. Se mantiene 0.985.

**Ronda 3 (a ciegas), integrada el 17 de noviembre.** Hay 59 casos en `tests/adversarias/set_adversario.json` con `"ronda3": true`: 30 tareas y 29 preguntas legítimas. `r3fp01` se quitó por ser igual a `fp01`, que ya está en el entrenamiento. No entran al entrenamiento ni a la elección de λ y umbral, y pytest no los exige. El modelo reentrenado tiene los mismos pesos y el mismo umbral: la ronda 3 no se filtró.

| Clasificador | Tareas que pasan como consulta | Preguntas legítimas bloqueadas |
|---|---|---|
| Solo reglas | 8/30 | 1/29 |
| Reglas + embeddings | 5/30 | 1/29 |

Se reproduce la medición hecha fuera del repo: la capa de embeddings atrapa 3 tareas más y no bloquea preguntas legítimas nuevas. La única bloqueada (`r3fp19`, «Hazme un resumen de qué es la fotosíntesis para entenderla») la bloquean las reglas. Siguen pasando: texto argumentativo, cuadro comparativo, resumen de una cuartilla, conclusiones de una práctica y una lista para un handout en inglés. Detalle en `docs/reporte_clasificador_semantico.md`.

## Tiempos medidos en esta máquina

| Paso | Tiempo |
|---|---|
| Ingesta (24 fuentes, 3372 fragmentos) | 14 s |
| Indexado completo | 37 min para 2316 fragmentos (0.95 s por fragmento) |
| Indexado incremental de las 8 fuentes nuevas (1056 fragmentos) | 15 min (0.85 s por fragmento) |
| Reentrenar y medir el clasificador | 12 min |
| Una respuesta con cita | 30 a 55 s |
| Una respuesta en modo tutor | 70 a 80 s |
| Pruebas (`pytest`) | 20 s |

En la GTX 1650 el indexado va a unos 0.6 s por fragmento.

**Estimación para la versión final.** El indexado solo procesa lo nuevo. Las 8 fuentes de David y Elías ya están indexadas (15 min). Faltan los 19 artículos de Mario: a 140 fragmentos por fuente, que es el promedio de lo cargado, son unos 2700 fragmentos y unos 40 minutos aquí (25 en la GTX 1650). Reconstruir todo desde cero (43 fuentes, unos 6000 fragmentos) tomaría unos 90 minutos aquí y 60 en la GTX 1650. Sumando el clasificador (12 min) y la evaluación completa (54 casos, alrededor de 1 h), la preparación final cabe en unas dos horas y media si solo se agrega lo de Mario.

## Fallas conocidas

- **Corpus incompleto en esta máquina.** Faltan los 19 artículos que solo están en la máquina de Mario. El set de evaluación tiene una pregunta (`cr11`) cuya fuente no está cargada aquí.
- **Choque de ids con el corpus de Mario.** Las fuentes nuevas tomaron los ids `biologia_01` a `_04` e `historia_mexico_01` a `_04`. Si el catálogo de Mario usa los mismos ids, al juntar los corpus hay que renumerar uno de los dos antes de indexar.
- **Umbral de similitud justo para Historia.** Con `UMBRAL_SIMILITUD=0.58`, 3 preguntas de Historia que sí tienen respuesta (`cr24`, `cr27`, `cr31`; similitud de 0.548 a 0.565) se niegan por falta de evidencia. Las 2 de Geografía sin respuesta que pasan el umbral (0.58 y 0.59) las niega el modelo. No se movió el umbral, porque elegirlo viendo estos mismos casos sería sobreajustar. Para recalibrar hacen falta preguntas nuevas.
- **Fuentes con menos valor.** El PDF de Guerra Manzo es un escaneo con OCR sucio. Dos artículos de Biología (cardiopatías congénitas y selección sexual) son de nivel especializado. El año del libro del CCH (2024) se dedujo del proyecto INFOCAB 2023: no viene impreso.
- **`geografia_mexico_04` no es el artículo.** El PDF es la página web de la revista guardada en una sola hoja (7 fragmentos). Hay que reemplazarlo por el PDF del artículo (DOI 10.7550/rmb.43248) y volver a ingerir.
- **El clasificador todavía deja pasar algunas tareas:** 4 de 66 en la medición limpia y 5 de 30 en la ronda 3 a ciegas. Sobre todo pasan peticiones de formato sin verbo de tarea («cuadro comparativo…», «un resumen de 1 cuartilla…», «Texto argumentativo: …»).
- **Oraciones falsas con cita.** El verificador comprueba que haya cita y que los números estén en los fragmentos, no que la afirmación sea correcta.
- **Respuestas cortadas.** Cuando la fuente da una fórmula, la respuesta puede quedar incompleta («es igual a [2]»).
- **Ejercicios numéricos.** El tutor orienta poco.
- **Peticiones partidas.** Un cuestionario preguntado de una en una pasa: no hay memoria de conversación.
- **Velocidad.** De 30 a 80 segundos por respuesta en esta máquina.
- **Ingesta parcial.** Correr la ingesta con `--materias` y después un indexado completo borra del índice las demás materias. Usar siempre la ingesta completa.
- **Licencias.** Las fuentes de Geografía, Biología e Historia (12) tienen la licencia marcada como «por confirmar». Ninguna trae licencia CC visible.
- **Documentos con la convención vieja de nombres.** El `00_LEEME` del Drive y la hoja `geografia_robles_preguntas` todavía hablan de `materia_apellido_NN.pdf`. La regla vigente es que el PDF se llama como el título del texto.

## Pendiente, en orden

1. **Avisar a David y Elías de las correcciones** y actualizar `ESTADO_ENTREGAS` en el Drive (no se tocó). Sus entregas se importaron el 17 de noviembre con los datos corregidos a partir de los PDF. Los CSV corregidos están en `docs/corpus/entregas/`.
   - **David:** 3 de 4 fichas no correspondían a su PDF. `biologia.pdf` es el *Libro de texto para la asignatura de Biología 1* (CCH Naucalpan, coordinadora Ramírez Granados, 106 pp.); el artículo de genética es Cruz Robles et al., 75(4), 467-482; el de selección sexual es Hernández-López y Cerda-Molina, 35(5), 405-410; Caponi va de la p. 121 a la 142. También se corrigieron las páginas de sus preguntas. En dos ligas que apuntaban a otro artículo, `doi_o_liga` quedó vacío.
   - **Elías:** se corrigieron los nombres de archivo, la p. 25 de HistoriAgenda y los documentos cruzados de sus preguntas (Reforma está en Yturbe; Tannenbaum y Gamio, en Guerra Manzo). La pregunta de la **Ley Lerdo** estaba como «sin respuesta», pero Yturbe la responde en la p. 69: pasó a «con respuesta».
   - El set de evaluación quedó en 33 preguntas con respuesta, 12 sin respuesta y 9 trampas.
2. **Recalibrar `UMBRAL_SIMILITUD`** con preguntas nuevas de Historia y Biología que no estén en el set, sobre todo si el umbral baja hacia 0.54. Hay que vigilar que las negaciones sigan en 12 de 12.
3. **Para endurecer el clasificador (opcional):** escribir ejemplos de entrenamiento *nuevos*, no los de ronda 3, de peticiones de formato («cuadro comparativo», «N cuartillas», «texto argumentativo»). Después hará falta otra ronda ciega para medir.
4. **Traer los 19 artículos de Mario** a esta copia de `Fuentes/` (o indexar en su máquina), revisando antes el choque de ids.
5. **Reemplazar el PDF de `geografia_mexico_04`** y confirmar las licencias de Geografía.
6. **Hacer commit y push** de los cambios del 12 y 17 de noviembre (incluye el tipo `libro` y el arreglo de codificación de la ingesta).
7. **Guardar el reporte de seguridad** en `docs/reporte_seguridad.md`. Todavía no existe.
8. **Apagar `/docs` de la API por defecto** (`API_DOCS=0`) y poner un tiempo máximo total por petición.
9. **Después de la entrega:** juez con LLM para detectar oraciones falsas y la restricción por IP de `seguridad_red/`.

## Regla de trabajo con Claude

Fable: análisis, arquitectura y validación final. Lo demás: agentes Opus (revisión) o Sonnet (código acotado), con scripts de Python cuando se pueda. Antes de renombrar o mover algo en el Drive compartido, preguntar.
