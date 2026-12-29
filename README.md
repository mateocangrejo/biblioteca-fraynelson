# Biblioteca Interactiva · Fray Nelson

Prototipo de biblioteca web para explorar el archivo público de [Fray Nelson Medina, OP](https://www.youtube.com/@fraynelson) (`@fraynelson`, ~18.500 videos en español sobre teología, filosofía, Biblia, preguntas y reflexión diaria).

La aplicación **no descarga ni rehospeda videos**. Cada ficha abre el reproductor oficial embebido de YouTube.

El catálogo incluido en este repositorio es una **muestra real** del canal (cientos de videos recientes, shorts, transmisiones y listas de cursos/series), clasificada por formato, tema y serie.

La app funciona sin backend: si no hay `VITE_SUPABASE_URL` ni `VITE_SUPABASE_ANON_KEY`, lee `public/data/catalog.json`. Para el plan gratuito en la nube (Supabase, GitHub Actions, Vercel o Cloudflare Pages) sigue [DEPLOY.md](DEPLOY.md).

## Qué incluye el prototipo

- Interfaz de streaming en español, usable en escritorio y móvil, con modo oscuro por defecto y modo claro opcional.
- Navegación tipo app: Inicio, Explorar, Series y Cursos, Temas y Mi Biblioteca.
- Inicio con destacado, rieles horizontales y acceso rápido a formatos y temas.
- Búsqueda instantánea sobre títulos, series, temas, etiquetas, resúmenes, subtemas, citas bíblicas e ideas clave. En modo Supabase, una consulta en lenguaje natural usa búsqueda híbrida (pgvector + full-text en español) vía `/api/semantic-search`, con respaldo léxico si la función no está disponible.
- Filtros por tema, formato, serie, duración y, cuando existan, ficha IA o transcripción.
- Orden por más recientes, más largos o más vistos.
- Ficha de serie con portada, duración total y episodios en orden.
- Mi Lista, Continuar viendo e historial persistidos en `localStorage`.
- Reproductor en modo teatro con el embed oficial de YouTube, cola «A continuación» y marcas de guardado/visto.
- Cuando hay datos extra, el teatro muestra resumen, ideas clave, citas bíblicas clicables y una transcripción con marcas de tiempo.

## Cómo ejecutarlo en local

Requisitos: Node.js 20+ y, si quieres refrescar datos, Python 3.11+ con `yt-dlp`.

```bash
npm install
npm run dev
```

Abre `http://127.0.0.1:5173`.

Para una build de producción:

```bash
npm run build
npm run preview
```

El catálogo ya clasificado vive en `public/data/catalog.json`, así que la app funciona sin volver a consultar YouTube.

## Actualizar el catálogo

```bash
python3 -m pip install -r scripts/requirements.txt
python3 scripts/ingest.py
```

`ingest.py` usa `yt-dlp --flat-playlist` y el feed RSS público del canal. No hace falta una API key para este prototipo.

Opciones útiles:

```bash
python3 scripts/ingest.py --videos 520 --shorts 70 --streams 50 --playlists 42
python3 scripts/ingest.py --from-raw   # reclasifica sin volver a descargar metadatos
python3 scripts/classify.py            # clasifica data/raw/catalog-raw.json o reenriquece el catálogo publicado
python3 scripts/classify.py --from-catalog
```

Los metadatos crudos se guardan en `data/raw/` (ignorado por git). El resultado publicable es `public/data/catalog.json`.

## Transcripciones en español

`scripts/transcripts.py` descarga subtítulos públicos en español (manuales primero; si no hay, automáticos `es` / `es-419` / `es-ES`) y los guarda en `data/transcripts/<video_id>.json`.

```bash
python3 -m pip install -r scripts/requirements.txt
python3 scripts/transcripts.py --prioritize --limit 30 --delay 1.5
python3 scripts/transcripts.py --ids K_YvKh3AG74,XMx91-e1VTU
python3 scripts/classify.py --from-catalog
```

Opciones:

| Flag | Efecto |
| --- | --- |
| `--limit N` | Intenta como máximo N videos |
| `--prioritize` | Prefiere cursos, charlas, Q&A y Exégesis Simple frente a Shorts y reflexiones diarias |
| `--ids id1,id2` | Solo esos videos del catálogo |
| `--delay SECONDS` | Pausa entre peticiones |
| `--force` | Vuelve a descargar aunque ya exista cache |

El script es reanudable: omite `data/transcripts/<id>.json` ya guardados. Si YouTube bloquea la IP (muy habitual en servidores y VMs de nube), registra el bloqueo, conserva lo ya descargado y termina sin romper el catálogo. En ese caso ejecuta el mismo comando desde tu Mac:

```bash
python3 scripts/transcripts.py --prioritize --limit 30 --delay 1.5
python3 scripts/classify.py --from-catalog
```

`classify.py --from-catalog` copia las transcripciones a `public/data/transcripts/<id>.json` y marca `hasTranscript` en el catálogo. El teatro carga esos segmentos solo al abrir el video.

## Clasificación por lotes con LLM

`scripts/classify_llm.py` habla con cualquier API de Chat Completions compatible con OpenAI. No hay que cambiar código para OpenAI, xAI/Grok, Gemini, OpenRouter u Ollama local.

Variables:

| Variable | Uso |
| --- | --- |
| `LLM_API_KEY` | Clave del proveedor. En Ollama local puede omitirse. |
| `LLM_BASE_URL` | Base URL compatible con OpenAI. Por defecto `https://api.openai.com/v1`. |
| `LLM_MODEL` | Modelo. Por defecto `gpt-4o-mini`. |

Ejemplos:

```bash
# OpenAI
export LLM_API_KEY=sk-...
export LLM_BASE_URL=https://api.openai.com/v1
export LLM_MODEL=gpt-4o-mini

# xAI / Grok
export LLM_API_KEY=xai-...
export LLM_BASE_URL=https://api.x.ai/v1
export LLM_MODEL=grok-2-latest

# Gemini (endpoint compatible con OpenAI)
export LLM_API_KEY=...
export LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
export LLM_MODEL=gemini-2.0-flash

# OpenRouter
export LLM_API_KEY=sk-or-...
export LLM_BASE_URL=https://openrouter.ai/api/v1
export LLM_MODEL=openai/gpt-4o-mini

# Ollama local, sin costo de API
export LLM_BASE_URL=http://localhost:11434/v1
export LLM_MODEL=llama3.2
```

Antes de gastar tokens:

```bash
python3 scripts/classify_llm.py --dry-run --limit 30
```

Clasificar y reconstruir el catálogo:

```bash
python3 scripts/classify_llm.py --limit 30 --concurrency 3
python3 scripts/classify.py --from-catalog
```

En el plan gratuito de Gemini conviene ir más despacio: `--concurrency 1 --delay 12`. El script reintenta HTTP 429/503 con backoff y `Retry-After`; si la cuota diaria se agota, detiene el resto del lote. Cuando existen `SUPABASE_URL` y `SUPABASE_SERVICE_ROLE_KEY`, `--skip-remote-enriched` omite videos ya enriquecidos con transcripción; las fichas `ai_enriched = true` y `has_transcript = false` se reclasifican cuando aparece la transcripción local. `--require-transcript` clasifica solo videos con transcripción local y omite el respaldo por título y descripción. Los fallos parciales no abortan la reconstrucción del catálogo.

Cada video queda cacheado en `data/llm_cache/<video_id>.json`. `--force` reclasifica; `--limit`, `--concurrency` y `--delay` controlan el lote. Si no hay clave ni cache, `classify.py` conserva la clasificación determinista para los 992 videos.

Por cada video el modelo devuelve `summary`, `topics`, `subtopics`, `scriptureRefs` y `keyTakeaways`. El catálogo publicado solo guarda esos campos ligeros; los segmentos con tiempo viven en `public/data/transcripts/`.

## Clasificación

`scripts/classify.py` asigna a cada video:

| Campo | Ejemplos |
| --- | --- |
| Formato | La Gracia, Fray Nelson te responde, Exégesis Simple, Evangelio del Día, DKmino, Vamos a Orar, Honestamente, Cursos y Series, Homilías y Misas, Charlas, Shorts |
| Temas | Oración y Espiritualidad, Sanación Interior y Liberación, Biblia y Exégesis, Teología y Doctrina, Iglesia e Historia, Filosofía y Cultura, Vida Cristiana y Familia, Santos y Liturgia, Vocación y Sacerdocio |
| Serie | Patrones como `[Eclesiología 6 de 12]`, `[Sanación y Liberación, 01]`, `Parte 1 de 2`, `Fray Nelson te responde 114`, más membresía en listas públicas |

La vía por defecto es determinista (títulos, duración, listas y palabras clave). Si hay cache LLM o transcripciones, se fusionan al reconstruir el catálogo.

## Nube en plan gratuito

Cuando existan las variables de Supabase, el frontend pide rieles, facetas, búsqueda paginada y transcripciones bajo demanda. El JSON estático sigue siendo el respaldo local.

```bash
python3 scripts/ingest_youtube_api.py --incremental --max-results 50
python3 scripts/transcripts.py --prioritize --limit 25
python3 scripts/classify_llm.py --limit 25 --concurrency 1 --delay 12 --rebuild-catalog --require-transcript
python3 scripts/sync_supabase.py --seed-from-catalog
python3 scripts/embed_videos.py --limit 40
```

`scripts/ingest_youtube_api.py` usa `YOUTUBE_API_KEY` y la lista de subidas `UU8BDeEogqEhK29bVPQeWzKA`. Si no hay clave, termina sin error y deja el catálogo como está. `scripts/transcripts.py` acepta `SUPADATA_API_KEY` y `TRANSCRIPT_PROXY_URL`; en un Mac sigue intentando YouTube directo.

`scripts/sync_supabase.py` actualiza metadatos (títulos, vistas, duración) y, si el catálogo local trae una ficha IA o transcripción nueva, también escribe esos campos. Si el JSON local no está enriquecido, conserva `ai_enriched`, el resumen, los temas IA y `has_transcript` que ya existan en Supabase. En corridas incrementales, `classify_llm.py` omite videos que Supabase ya enriqueció con transcripción. Si una ficha remota quedó `ai_enriched = true` y `has_transcript = false`, se reclasifica cuando aparece la transcripción local y el upsert sobrescribe el resumen anterior. `transcripts.py` omite videos que ya tienen transcripción remota, salvo `--force`.

El workflow `.github/workflows/weekly-ingest.yml` corre los lunes a las 11:00 UTC. La checklist de lanzamiento está en [DEPLOY.md](DEPLOY.md).

## Pruebas

```bash
python3 -m pip install -r scripts/requirements.txt
python3 -m pytest tests -q
npm run build
```

## Estructura

```
public/data/catalog.json          Catálogo clasificado que consume la app
public/data/transcripts/          Segmentos con tiempo, cargados al abrir el teatro
data/transcripts/                 Cache local de subtítulos en español
data/llm_cache/                   Cache local de fichas LLM
scripts/ingest.py                 Descarga la muestra pública y dispara la clasificación
scripts/ingest_youtube_api.py     Ingesta incremental con YouTube Data API v3
scripts/transcripts.py            Transcripciones reanudables en español
scripts/classify_llm.py           Clasificador LLM agnóstico de proveedor
scripts/classify.py               Formatos, temas, series y fusión de cache IA
scripts/sync.py                   Punto de entrada para una sincronización
scripts/sync_supabase.py          Upsert del catálogo hacia Supabase
scripts/embed_videos.py           Embeddings Gemini 768-d para búsqueda híbrida
supabase/migrations/001_initial.sql  Esquema, búsqueda en español y RLS
supabase/migrations/003_semantic_search.sql  pgvector + RPC hybrid_search_videos
api/semantic-search.ts            Función Vercel: embebe la consulta y llama al RPC
src/                              Aplicación React + Vite
```

## Licencia y uso del contenido

Los videos, miniaturas, subtítulos y marcas pertenecen a sus titulares. Esta biblioteca solo organiza metadatos públicos y embebe el reproductor de YouTube.
