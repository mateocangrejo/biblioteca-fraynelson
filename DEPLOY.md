# Despliegue gratuito · Biblioteca Fray Nelson

Esta guía deja la biblioteca en un stack de plan gratuito:

- **Supabase** (Postgres 500 MB) para metadatos, búsqueda en español y transcripciones bajo demanda
- **GitHub Actions** con cron semanal para ingerir videos nuevos
- **Vercel** (recomendado: incluye la función `/api/semantic-search`) o **Cloudflare Pages** para el frontend
- **Google AI Studio** (`gemini-embedding-2`, capa gratuita) para embeddings de 768 dimensiones

Si no defines `VITE_SUPABASE_URL` y `VITE_SUPABASE_ANON_KEY`, la app sigue leyendo `public/data/catalog.json` y `public/data/transcripts/<id>.json`.

## 1. Crear el proyecto en Supabase

1. Entra en [https://supabase.com](https://supabase.com) y crea un proyecto gratuito.
2. Abre **SQL Editor**, pega el contenido de `supabase/migrations/001_initial.sql` y ejecútalo. Si el proyecto ya tenía una versión anterior de ese archivo, ejecuta también `supabase/migrations/002_service_role_and_rpc_casts.sql`. Para la búsqueda híbrida, ejecuta además `supabase/migrations/003_semantic_search.sql`.
3. En **Project Settings → API** copia:
   - `Project URL` → `SUPABASE_URL` / `VITE_SUPABASE_URL`
   - `anon public` → `VITE_SUPABASE_ANON_KEY`
   - `service_role` → `SUPABASE_SERVICE_ROLE_KEY` (solo servidor; nunca la pongas en Vercel como variable `VITE_`)

El esquema guarda fichas ligeras en `videos` y los segmentos con tiempo en `video_transcripts`. El teatro pide la transcripción al abrir un video. Con ~18.500 fichas de metadatos el proyecto cabe de sobra en 500 MB; las transcripciones completas de todo el canal pueden acercarse al tope, así que conviene empezar por cursos, charlas y Q&A.

## 2. Sembrar el catálogo actual

En tu máquina, con el SQL ya aplicado:

```bash
python3 -m pip install -r scripts/requirements.txt
export SUPABASE_URL=https://TU-PROYECTO.supabase.co
export SUPABASE_SERVICE_ROLE_KEY=eyJ...
python3 scripts/sync_supabase.py --seed-from-catalog
```

Eso sube `public/data/catalog.json` y cualquier `data/transcripts/<id>.json` o `public/data/transcripts/<id>.json`. Si el proyecto ya tiene fichas IA o transcripciones, el upsert conserva esos campos cuando el catálogo local no viene enriquecido.

`--dry-run` muestra cuántas filas se enviarían sin llamar a Supabase.

## 3. Secretos de GitHub Actions

En el repositorio: **Settings → Secrets and variables → Actions**.

| Secreto | Obligatorio para la nube | Uso |
| --- | --- | --- |
| `SUPABASE_URL` | Sí, para sincronizar | URL del proyecto |
| `SUPABASE_SERVICE_ROLE_KEY` | Sí, para sincronizar | Escritura desde el workflow |
| `YOUTUBE_API_KEY` | Recomendado | Ingesta incremental Data API v3 |
| `LLM_API_KEY` | Opcional | Fichas IA (`summary`, temas, citas) y embeddings Gemini si no hay `GEMINI_API_KEY` |
| `GEMINI_API_KEY` | Opcional | Embeddings `gemini-embedding-2`. Si falta, el script usa `LLM_API_KEY` |
| `LLM_BASE_URL` | Opcional | API compatible con OpenAI |
| `LLM_MODEL` | Opcional | Modelo |
| `SUPADATA_API_KEY` | Opcional | Transcripciones cuando YouTube bloquea IPs de nube |
| `TRANSCRIPT_PROXY_URL` | Opcional | Proxy residencial para `youtube-transcript-api` |

YouTube Data API: en Google Cloud activa **YouTube Data API v3** y crea una clave. El canal es `UC8BDeEogqEhK29bVPQeWzKA`; la lista de subidas es `UU8BDeEogqEhK29bVPQeWzKA`.

## 4. Probar el workflow semanal

El archivo `.github/workflows/weekly-ingest.yml` corre los lunes a las 11:00 UTC (6:00 AM Colombia) y también a mano.

1. Abre **Actions → Weekly cloud ingest → Run workflow**.
2. Para la primera carga remota, marca `seed_from_catalog`.
3. En corridas normales deja `max_videos` en 50, `seed_from_catalog` apagado, `embed_limit` en 40 y `skip_llm` / `skip_embeddings` según tengas clave Gemini.

Si un secreto opcional falta, el job lo registra y omite ese paso. Sin YouTube API se conserva el catálogo del repo. Sin Supabase, la sincronización se omite y el JSON estático sigue sirviendo.

Orden de una corrida normal:

1. Ingesta incremental de videos nuevos
2. Transcripciones en español (Supadata, proxy o YouTube directo)
3. Clasificación LLM si hay `LLM_API_KEY` (concurrencia 1, pausa de 12 s, `--require-transcript`, omite fichas ya enriquecidas con transcripción en Supabase)
4. Fusión al catálogo y upsert a Supabase, aunque la clasificación LLM haya quedado parcial por cuota o 503. Conserva fichas IA y transcripciones que ya estén en la base, y actualiza fichas que antes se clasificaron solo con título y descripción
5. Embeddings Gemini (`scripts/embed_videos.py`) para los videos cuyo texto cambió o aún no tienen vector
6. Si la clave o el modelo LLM son inválidos (HTTP 401/404), el job termina en error **después** de fusionar, sincronizar e intentar embeddings

Para el primer backfill de los ~992 videos ya sembrados, después de aplicar la migración 003:

```bash
export SUPABASE_URL=https://TU-PROYECTO.supabase.co
export SUPABASE_SERVICE_ROLE_KEY=eyJ...
export LLM_API_KEY=...   # o GEMINI_API_KEY
python3 scripts/embed_videos.py --limit 0
```

`--limit 0` recorre todos los pendientes. El workflow semanal embebe 40 por corrida; en **Run workflow** puedes subir `embed_limit` o poner `0`. Si Gemini responde 429/503, el script reintenta, guarda lo ya embebido y termina sin tumbar el job.

## 5. Publicar el frontend

### Vercel

1. Importa `mateocangrejo/biblioteca-fraynelson`. Si Vercel activa la detección Multi-Service y marca `scripts/`, elige **Import single project → `app` (Vite)**.
2. Framework: Vite. Build: `npm run build`. Output: `dist`.
3. Variables:
   - `VITE_SUPABASE_URL`
   - `VITE_SUPABASE_ANON_KEY`
   - `GEMINI_API_KEY` (solo servidor; la misma clave que `LLM_API_KEY` en GitHub). Sin ella, `/api/semantic-search` responde 503 y el frontend vuelve a `search_videos`.
4. `vercel.json` reescribe las rutas SPA a `index.html` y deja `/api/*` para la función serverless. La app usa hash (`#/explorar`), así que también funciona sin rewrite.

Tras el merge, los dos pasos manuales son:

1. Ejecutar `supabase/migrations/003_semantic_search.sql` en el SQL Editor de Supabase.
2. Añadir `GEMINI_API_KEY` (el mismo valor que el secreto `LLM_API_KEY` de GitHub) en **Vercel → Settings → Environment Variables**, y redeploy.

Luego corre el backfill de embeddings (`python3 scripts/embed_videos.py --limit 0` o el workflow con `embed_limit=0`).

### Cloudflare Pages

1. Conecta el mismo repositorio.
2. Build command: `npm run build`. Output directory: `dist`.
3. Las mismas variables `VITE_SUPABASE_*`.
4. `public/_redirects` ya incluye el fallback SPA.
5. Cloudflare Pages no ejecuta `api/semantic-search.ts`. La búsqueda sigue funcionando con el RPC léxico `search_videos`.

Tras el deploy, abre Inicio, busca en Explorar y abre un video. Si las variables `VITE_` no están, verás el mismo catálogo de muestra que en local.

## 6. Comprobar en local

Sin Supabase (modo prototipo):

```bash
npm install
npm run dev
```

Con Supabase, crea `.env.local`:

```bash
VITE_SUPABASE_URL=https://TU-PROYECTO.supabase.co
VITE_SUPABASE_ANON_KEY=eyJ...
```

La clave `anon` solo puede leer: RLS permite `SELECT` público y reserva escrituras a `service_role`.

## Capacidad del plan gratuito

| Recurso | Límite típico | Cómo lo usa este proyecto |
| --- | --- | --- |
| Supabase Postgres | 500 MB | Metadatos + fichas IA; transcripciones bajo demanda |
| YouTube Data API | 10.000 unidades/día | Un delta semanal gasta decenas de unidades |
| GitHub Actions | minutos del plan free | Un job semanal de ingesta |
| Vercel / Cloudflare Pages | hosting estático + función `/api/semantic-search` | SPA Vite; la clave Gemini vive solo en el servidor |
| Google AI Studio | `gemini-embedding-2` en capa gratuita | Un embedding por video (~992) y uno por consulta de búsqueda |

No se rehospedan videos: cada ficha abre el embed oficial de YouTube.
