# Auditoría de dependencias

Fecha: 11 de noviembre de 2026. Comando:

```
pip install pip-audit
pip-audit -r requirements.txt -r frontend/requirements.txt
```

## Resultado

Solo un paquete con vulnerabilidades conocidas: **chromadb 1.5.9**, con 4 vulnerabilidades distintas y sin
versión corregida publicada. `pip-audit` imprime 5 líneas porque repite una (PYSEC-2026-311 sale dos veces).
Se volvió a correr el 12 de noviembre de 2026 con el mismo resultado.

| Aviso | Qué permite | ¿Afecta a este proyecto? |
|---|---|---|
| CVE-2026-45829 (GHSA-f4j7-r4q5-qw2c) | Ejecutar código en un **servidor** Chroma enviando un modelo malicioso a `/api/v2/.../collections` | No |
| CVE-2026-45833 (GHSA-36p7-vc44-83pf) | Lo mismo, con un usuario autenticado del **servidor** | No |
| CVE-2026-45831 (GHSA-xph7-9rjv-w5fr) | Saltarse permisos entre inquilinos en el **servidor** (SimpleRBACAuthorizationProvider) | No |
| CVE-2026-45830 (GHSA-2wm9-hf6c-p5cr) | Leer o modificar colecciones de otros inquilinos en el **servidor** | No |

## Por qué no afecta

Las cuatro vulnerabilidades están en el servidor HTTP de Chroma. Este proyecto usa Chroma **embebido**
(`chromadb.PersistentClient` en `backend/app/recuperacion/indice.py`): la base vectorial es una carpeta
local y no se levanta ningún servidor de Chroma ni se abre ningún puerto. La única entrada al sistema es
la API de FastAPI, que nunca pasa datos del usuario a la configuración de colecciones de Chroma.

## Qué hacer

- **No** levantar Chroma como servidor (`chroma run`) ni usar `chromadb.HttpClient` mientras no haya versión corregida.
- Volver a correr `pip-audit` antes de la entrega y actualizar `chromadb` cuando salga la corrección.
