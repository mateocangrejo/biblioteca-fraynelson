# Biblioteca Interactiva · Fray Nelson

Prototipo de biblioteca web para explorar el archivo público de [Fray Nelson Medina, OP](https://www.youtube.com/@fraynelson) (`@fraynelson`, ~18.500 videos en español sobre teología, filosofía, Biblia, preguntas y reflexión diaria).

La aplicación **no descarga ni rehospeda videos**. Cada ficha abre el reproductor oficial embebido de YouTube.

El catálogo incluido en este repositorio es una **muestra real** del canal (cientos de videos recientes, shorts, transmisiones y listas de cursos/series), clasificada por formato, tema y serie.

## Qué incluye el prototipo

- Interfaz de streaming en español, usable en escritorio y móvil, con modo oscuro por defecto y modo claro opcional.
- Navegación tipo app: Inicio, Explorar, Series y Cursos, Temas y Mi Biblioteca.
- Inicio con destacado, rieles horizontales y acceso rápido a formatos y temas.
- Búsqueda instantánea sobre títulos, series, temas y etiquetas.
- Filtros por tema, formato, serie y duración (Shorts, cortos, medios, largos).
- Orden por más recientes, más largos o más vistos.
- Ficha de serie con portada, duración total y episodios en orden.
- Mi Lista, Continuar viendo e historial persistidos en `localStorage`.
- Reproductor en modo teatro con el embed oficial de YouTube, cola «A continuación» y marcas de guardado/visto.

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
python3 scripts/classify.py            # solo clasificación sobre data/raw/catalog-raw.json
```

Los metadatos crudos se guardan en `data/raw/` (ignorado por git). El resultado publicable es `public/data/catalog.json`.

## Clasificación

`scripts/classify.py` asigna a cada video:

| Campo | Ejemplos |
| --- | --- |
| Formato | La Gracia, Fray Nelson te responde, Exégesis Simple, Evangelio del Día, DKmino, Vamos a Orar, Honestamente, Cursos y Series, Homilías y Misas, Charlas, Shorts |
| Temas | Oración y Espiritualidad, Sanación Interior y Liberación, Biblia y Exégesis, Teología y Doctrina, Iglesia e Historia, Filosofía y Cultura, Vida Cristiana y Familia, Santos y Liturgia, Vocación y Sacerdocio |
| Serie | Patrones como `[Eclesiología 6 de 12]`, `[Sanación y Liberación, 01]`, `Parte 1 de 2`, `Fray Nelson te responde 114`, más membresía en listas públicas |

La vía por defecto es determinista (títulos, duración, listas y palabras clave). El esquema ya está listo para enriquecerse con IA.

## Cómo escalar a los ~18.500 videos y sincronizar a diario

1. **Ingesta completa con YouTube Data API v3** (cuando haya `YOUTUBE_API_KEY`):
   - Resolver el canal `@fraynelson`.
   - Paginar `playlistItems.list` sobre la lista de subidas (`UU…`).
   - Pedir `videos.list` en lotes de 50 para duración ISO-8601, vistas, descripción y etiquetas.
   - Paginar `playlists.list` + `playlistItems.list` para series oficiales.
2. **Sincronización diaria**:
   - Comparar el feed RSS o `playlistItems` de subidas contra el catálogo local.
   - Insertar solo IDs nuevos y reclasificar el delta.
   - Programar `python3 scripts/sync.py` en cron o un worker.
3. **Transcripciones** (hook `transcript_hook`):
   - Extraer subtítulos públicos en español cuando existan.
   - Usar el texto para desambiguar temas en videos con títulos genéricos.
4. **Clasificación por lotes con LLM** (hook `llm_classify_batch`):
   - Definir `BIBLIOTECA_LLM_URL` y enviar `{id, title, description, transcript}`.
   - Pedir JSON estable: `format`, `topics[]`, `series`, `tags[]`.
   - Conservar la clasificación determinista como respaldo si el modelo no responde.
5. **Almacenamiento**:
   - El prototipo usa JSON estático para carga inmediata.
   - A escala, conviene SQLite/Postgres con índices de búsqueda (título, tema, serie) y el mismo esquema de catálogo para el frontend.

`classify.py` ya consulta esas variables de entorno y, si no están definidas, sigue 100 % determinista.

## Estructura

```
public/data/catalog.json   Catálogo clasificado que consume la app
scripts/ingest.py          Descarga la muestra pública y dispara la clasificación
scripts/classify.py        Formatos, temas, series y hooks de API/LLM/transcripción
scripts/sync.py            Punto de entrada para una sincronización diaria
src/                       Aplicación React + Vite
```

## Licencia y uso del contenido

Los videos, miniaturas y marcas pertenecen a sus titulares. Esta biblioteca solo organiza metadatos públicos y embebe el reproductor de YouTube.
