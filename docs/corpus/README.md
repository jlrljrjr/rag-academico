# 01 · Corpus de datos

Aquí se documenta el **corpus controlado** del asistente RAG (`02_rag_academico`): qué textos se usan,
cómo se eligen y cómo se registran para citarlos en APA.

Los PDFs del equipo se entregan en la **carpeta compartida de Google Drive** (ver el documento `00_LEEME` ahí).
Esa carpeta es de todo el equipo: se consulta, no se reorganiza desde aquí. Este repositorio solo guarda
las instrucciones, la estructura y las plantillas, no los PDFs.

## Materias

| Carpeta | Materia | Estado |
|---|---|---|
| `fisica/` | Física | Ejemplos listos (capítulos de OpenStax) |
| `quimica/` | Química | Ejemplos listos (capítulos de OpenStax) |
| `biologia/` | Biología | **Faltan textos**: célula, fotosíntesis, genética, ecosistemas |
| `historia_mexico/` | Historia de México | **Faltan textos**: Independencia, Reforma, Revolución |
| `geografia_mexico/` | Geografía de México | En entrega |

## Estructura

```
01_corpus_datos/
├── fisica/
├── quimica/
├── biologia/
├── historia_mexico/
├── geografia_mexico/
├── metadatos/
│   ├── catalogo.csv     # Mismas columnas que plantilla_datos del Drive: una fila por PDF
│   └── preguntas.csv    # Mismas columnas que plantilla_preguntas del Drive
├── FUENTES_REQUERIDAS.md
└── README.md
```

## Qué texto sirve

- Explica el tema: capítulo de libro de texto, artículo de revisión o de divulgación académica.
- Nivel prepa o primeros semestres de carrera.
- En **español** y de **acceso abierto**.
- De **5 a 40 páginas**.
- PDF con **texto seleccionable**: si puedes copiar y pegar un párrafo, sirve.

**No sirven:** Wikipedia, blogs, Monografías, Rincón del Vago, PDFs escaneados, artículos muy
especializados ni los de "cómo enseñar" el tema.

**Dónde buscar:** SciELO, Redalyc y repositorios universitarios. Google Scholar, solo para encontrarlos.

## Cómo se entrega (en el Drive)

1. Cada quien entrega **4 textos de una sola materia**.
2. Nombre del PDF: `materia_apellido_01.pdf`, `materia_apellido_02.pdf`… (por ejemplo `biologia_perez_01.pdf`).
3. Una fila por PDF en una copia de `plantilla_datos`. Los datos (autores, año, revista, páginas, DOI)
   se sacan del documento mismo, porque de ahí se arma la cita APA.
4. En una copia de `plantilla_preguntas`: **5 preguntas** cuya respuesta sí esté en los textos
   (con documento y página) y **2 del mismo tema** cuya respuesta no esté en ninguno.

Fecha límite: **sábado 14 de noviembre de 2026**, en la noche.

## Columnas

`catalogo.csv` (igual que `plantilla_datos`):

| Columna | Ejemplo |
|---|---|
| archivo | `fisica/fisica_openstax_movimiento-rectilineo.pdf` |
| materia | `fisica` |
| tema | `cinematica` |
| titulo | Movimiento rectilíneo |
| autores | Separados por comas |
| anio | 2021 |
| revista_o_editorial | OpenStax |
| volumen, numero | Si aplica |
| paginas | `117-168` |
| doi_o_liga | DOI o liga oficial |
| revisado_por | Quién revisó la fila |

`preguntas.csv` (igual que `plantilla_preguntas`): `materia`, `pregunta`, `tiene_respuesta` (SI/NO),
`documento`, `pagina`, `quien_la_escribio`.

## Cómo llega al RAG

El proyecto 02 lee el corpus de la carpeta `Fuentes/`, junto a la carpeta del repo (`../Fuentes`):
los PDFs por materia y un `catalogo.csv`. Cuando se cierran las entregas:

1. Se copian los PDFs del Drive a `Fuentes/<materia>/`.
2. Se agregan sus filas a `Fuentes/catalogo.csv`. El catálogo del RAG tiene columnas extra
   (`id`, `tipo`, `pagina_inicio_en_libro`…) que se llenan a partir de estas.
3. Se corre la ingesta y el indexado en `02_rag_academico`, y las preguntas se suman a
   `tests/evaluacion/set_evaluacion.json`.
