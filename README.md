# 02 · RAG-Académico (backend + interfaz)

Prototipo del asistente de investigación descrito en el registro del Proyecto Integrador (UMG, Ciclo 2027-I).

**Qué hace:** responde preguntas **solo** con información del corpus controlado (`../01_corpus_datos`),
muestra el fragmento de origen y genera la **cita en formato APA**.

**Qué NO hace:** no inventa información, no responde fuera del corpus y no resuelve tareas por el estudiante.

## Estructura

```
02_rag_academico/
├── backend/
│   └── app/
│       ├── api/             # Endpoints HTTP (ej. POST /preguntar, GET /fuentes)
│       ├── ingesta/         # Lectura de PDFs, limpieza y división en fragmentos (chunks)
│       ├── recuperacion/    # Embeddings + búsqueda en la base vectorial
│       ├── generacion/      # Prompt al LLM y control de "no alucinar"
│       ├── citacion_apa/    # Genera la cita APA desde metadatos/catalogo.csv
│       └── seguridad_red/   # Restricción por IP / rangos del laboratorio
├── frontend/                # Interfaz visual (chat)
├── config/                  # Configuración (.env.example, IPs permitidas, parámetros)
├── datos/
│   ├── procesados/          # Fragmentos ya limpios (generado, no se versiona)
│   └── vectorstore/         # Índice vectorial (generado, no se versiona)
├── notebooks/               # Experimentos y pruebas rápidas
├── tests/                   # Pruebas automáticas y preguntas de evaluación
└── docs/                    # Diagramas, decisiones técnicas, reportes de pruebas
```

## Flujo del sistema

1. **Ingesta:** PDF → texto → fragmentos (~500–1000 caracteres con traslape) + metadatos de la fuente.
2. **Indexado:** cada fragmento se convierte en embedding y se guarda en la base vectorial.
3. **Consulta:** la pregunta del usuario se convierte en embedding y se recuperan los *k* fragmentos más parecidos.
4. **Generación:** el LLM responde usando **únicamente** esos fragmentos.
   Si la similitud es baja o no hay evidencia, responde: *"No encontré esta información en las fuentes disponibles."*
5. **Citación:** la respuesta incluye la referencia APA y la página de cada fragmento usado.

## Stack sugerido (por definir en equipo)

| Capa | Opción sugerida |
|------|-----------------|
| Lenguaje | Python 3.11+ |
| API | FastAPI |
| Interfaz | Streamlit (rápido para prototipo) |
| Lectura de PDF | pypdf / PyMuPDF |
| Embeddings | sentence-transformers (modelo multilingüe) |
| Base vectorial | ChromaDB o FAISS |
| LLM | Modelo vía API o local (Ollama) |
| Pruebas | pytest |

## Requisitos clave (del registro del proyecto)

- [ ] Responder solo con el corpus controlado
- [ ] Mostrar siempre la fuente y la cita APA
- [ ] Control de "no alucinar" (umbral de similitud + instrucción estricta al modelo)
- [ ] Acceso restringido a IPs / rangos de la red del laboratorio
- [ ] Orientar al estudiante, no entregarle la tarea resuelta

## Convenciones

- Código en `snake_case`, comentarios y documentación en español.
- Credenciales y llaves **solo** en `config/.env` (nunca se suben al repositorio).
- `datos/procesados/` y `datos/vectorstore/` se regeneran; no se versionan.

## Relación con la carpeta 03

Este proyecto será el **repositorio de prueba** del gestor de repositorios con IA (`../03_gestor_repositorios_ia`).
Por eso conviene trabajar con commits pequeños y mensajes claros desde el inicio.
