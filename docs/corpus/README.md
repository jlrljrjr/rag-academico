# Corpus de datos

Aquí se documenta el **corpus controlado** del asistente: qué textos se usan, cómo se eligen, cómo los
entrega el equipo y cómo llegan al sistema. Esta carpeta (`docs/corpus/`) solo guarda instrucciones y
plantillas; los PDF no se versionan.

Hay dos lugares distintos y no hay que confundirlos:

| Lugar | Qué es | Quién lo llena |
|---|---|---|
| **Drive del equipo** (`02_entregas/`) | Donde cada quien sube sus PDF y sus dos hojas | Cada integrante |
| **`Fuentes/`** (junto a la carpeta del repo, `../Fuentes`) | El corpus que lee el sistema: PDF por materia y `catalogo.csv` | Quien integra, con el importador |

## Materias

| Carpeta | Materia | Estado al 12 de noviembre de 2026 |
|---|---|---|
| `fisica/` | Física | 8 capítulos de OpenStax, cargados |
| `quimica/` | Química | 4 capítulos de OpenStax, cargados |
| `geografia_mexico/` | Geografía de México | 4 artículos, cargados |
| `biologia/` | Biología | **Faltan textos**: célula, fotosíntesis, genética, ecosistemas |
| `historia_mexico/` | Historia de México | **Faltan textos**: Independencia, Reforma, Revolución |

## Qué texto sirve

- Explica el tema: capítulo de libro de texto, artículo de revisión o de divulgación académica.
- Nivel prepa o primeros semestres de carrera.
- En **español** y de **acceso abierto**.
- De **5 a 40 páginas**.
- PDF con **texto seleccionable**: si puedes copiar y pegar un párrafo, sirve.
- Tiene que ser el PDF del artículo, no la página web de la revista guardada como PDF.

**No sirven:** Wikipedia, blogs, Monografías, Rincón del Vago, PDF escaneados, artículos muy
especializados ni los de "cómo enseñar" el tema.

**Dónde buscar:** SciELO, Redalyc y repositorios universitarios. Google Scholar, solo para encontrarlos.

## Cómo se entrega (en el Drive)

1. Cada quien entrega **4 textos de una sola materia**.
2. Nombre del PDF: **el título del texto**, tal como aparece en el documento
   (por ejemplo `Distribución de la precipitación en la República Mexicana.pdf`).
3. Una fila por PDF en una copia de `plantilla_datos`. Los datos (autores, año, revista, páginas, DOI)
   se sacan del documento mismo, porque de ahí se arma la cita APA.
4. En una copia de `plantilla_preguntas`: **5 preguntas** cuya respuesta sí esté en los textos
   (con documento y página) y **2 del mismo tema** cuya respuesta no esté en ninguno.

Fecha límite: **sábado 14 de noviembre de 2026**, en la noche.

## Los dos formatos de catálogo

Son archivos distintos con columnas distintas. El sistema **solo** lee el segundo.

### 1. Plantilla de entrega: `metadatos/plantilla_entrega.csv`

Las mismas columnas que `plantilla_datos` del Drive. Es lo que llena cada integrante.

| Columna | Ejemplo |
|---|---|
| archivo | `biologia/Título del texto.pdf` (carpeta y nombre del PDF en el Drive) |
| materia | `biologia` |
| tema | `celula` |
| titulo | Tal como aparece en el documento |
| autores | `Apellido, Nombre; Apellido, Nombre` |
| anio | 2021 |
| revista_o_editorial | Nombre de la revista |
| volumen, numero | Si aplica |
| paginas | `117-168` |
| doi_o_liga | DOI o liga oficial |
| revisado_por | Quién revisó la fila |

`metadatos/preguntas.csv` tiene las columnas de `plantilla_preguntas`: `materia`, `pregunta`,
`tiene_respuesta` (SI/NO), `documento`, `pagina`, `quien_la_escribio`.

### 2. Catálogo del sistema: `Fuentes/catalogo.csv`

Ejemplo con las columnas reales y las fuentes cargadas hoy: `metadatos/catalogo_sistema_ejemplo.csv`.
Se guarda en UTF-8 con BOM. Si falta una columna obligatoria, la API responde 503 y lo dice.

| Columna | Obligatoria | De dónde sale |
|---|---|---|
| id | sí | `materia_NN`, consecutivo por materia (`geografia_mexico_01`); lo asigna el importador |
| archivo | sí | `materia/Título.pdf`, relativo a `Fuentes/`. En Windows el nombre no puede llevar `:` ni `?`; el importador los quita |
| materia | sí | `fisica`, `quimica`, `biologia`, `historia_mexico` o `geografia_mexico` |
| topico | sí | `tema` de la entrega |
| titulo | sí | Igual |
| tipo | sí | `articulo` o `capitulo_libro` |
| anio | sí | Igual |
| licencia | sí | Licencia del documento |
| autores | no | Separados por `;` |
| revista_o_editorial, volumen, numero, paginas | no | Igual |
| doi | no | De `doi_o_liga`, si es un DOI |
| url_fuente | no | De `doi_o_liga`, si es una liga |
| libro_titulo, pagina_inicio_en_libro | no | Solo capítulos de libro |
| num_paginas_pdf | no | Se cuenta del PDF |
| validado_por | no | `revisado_por` de la entrega |

## Cómo llega una entrega al sistema

1. Descargar los PDF del Drive y copiarlos a `Fuentes/<materia>/` con su nombre (el título).
2. Descargar la hoja de datos (y la de preguntas) como CSV.
3. Validar sin escribir nada:
   ```
   python -m backend.app.ingesta.importar_entrega entrega.csv --preguntas preguntas.csv
   ```
   Revisa que el PDF exista y tenga texto, el año, las páginas y que no haya documentos repetidos.
4. Si no hay errores, repetir con `--aplicar`: agrega las filas a `Fuentes/catalogo.csv` y las preguntas
   a `tests/evaluacion/set_evaluacion.json`.
5. Ingesta e indexado completos (el indexado solo procesa lo nuevo):
   ```
   python -m backend.app.ingesta.pipeline
   python -m backend.app.recuperacion.indexar
   ```
   No usar `--materias` en la ingesta si después se indexa todo: el indexado borra del índice lo que
   no esté en la última ingesta.
6. Correr la evaluación: `python -m tests.evaluacion.evaluar`.
