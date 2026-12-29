-- Búsqueda híbrida: pgvector (coseno) + full-text en español.
-- Ejecutar en el SQL Editor de Supabase después de 001 y 002.
-- El plan gratuito incluye pgvector. Los embeddings (768 dims) los escribe
-- scripts/embed_videos.py; la consulta en vivo pasa por /api/semantic-search.

CREATE SCHEMA IF NOT EXISTS extensions;
SET search_path = public, extensions;

DO $$
BEGIN
  CREATE EXTENSION IF NOT EXISTS vector;
EXCEPTION
  WHEN OTHERS THEN
    CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions;
END;
$$;

ALTER TABLE public.videos
  ADD COLUMN IF NOT EXISTS embedding vector(768),
  ADD COLUMN IF NOT EXISTS embedding_source_hash text,
  ADD COLUMN IF NOT EXISTS embedded_at timestamptz;

CREATE INDEX IF NOT EXISTS videos_embedding_hnsw
  ON public.videos
  USING hnsw (embedding vector_cosine_ops);

CREATE INDEX IF NOT EXISTS videos_embedding_source_hash_idx
  ON public.videos (embedding_source_hash);

CREATE OR REPLACE FUNCTION public.parse_embedding(p_embedding text)
RETURNS vector(768)
LANGUAGE plpgsql
IMMUTABLE
PARALLEL SAFE
SET search_path = public, extensions
AS $$
DECLARE
  parsed vector(768);
BEGIN
  IF p_embedding IS NULL OR btrim(p_embedding) = '' THEN
    RETURN NULL;
  END IF;
  BEGIN
    parsed := btrim(p_embedding)::vector(768);
  EXCEPTION
    WHEN OTHERS THEN
      RETURN NULL;
  END;
  RETURN parsed;
END;
$$;

CREATE OR REPLACE FUNCTION public.hybrid_search_videos(
  p_query text DEFAULT '',
  p_embedding text DEFAULT NULL,
  p_topic text DEFAULT NULL,
  p_format text DEFAULT NULL,
  p_series text DEFAULT NULL,
  p_duration text DEFAULT NULL,
  p_enriched text DEFAULT NULL,
  p_sort text DEFAULT 'newest',
  p_limit integer DEFAULT 48,
  p_offset integer DEFAULT 0
)
RETURNS jsonb
LANGUAGE plpgsql
STABLE
SECURITY INVOKER
SET search_path = public, extensions
AS $$
DECLARE
  cleaned text := trim(coalesce(p_query, ''));
  folded text := public.fn_unaccent(cleaned);
  ts_query tsquery;
  query_vec vector(768);
  total integer;
  payload jsonb;
  page_limit integer := greatest(1, least(coalesce(p_limit, 48), 100));
  page_offset integer := greatest(0, coalesce(p_offset, 0));
  semantic_pool integer := 96;
  rrf_k integer := 60;
BEGIN
  query_vec := public.parse_embedding(p_embedding);

  -- Sin consulta o sin vector usable, conserva el RPC léxico existente.
  IF cleaned = '' OR query_vec IS NULL THEN
    RETURN public.search_videos(
      p_query,
      p_topic,
      p_format,
      p_series,
      p_duration,
      p_enriched,
      p_sort,
      p_limit,
      p_offset
    );
  END IF;

  ts_query := websearch_to_tsquery('spanish', folded);

  WITH filtered AS (
    SELECT
      v.id,
      v.embedding,
      v.search_vector,
      v.duration,
      v.view_count,
      v.published_at,
      v.channel_order,
      v.title,
      v.series_title,
      v.summary,
      v.scripture_refs
    FROM public.videos v
    WHERE (p_topic IS NULL OR p_topic = '' OR p_topic = ANY (v.topics))
      AND (p_format IS NULL OR p_format = '' OR v.format = p_format)
      AND (p_series IS NULL OR p_series = '' OR v.series_id = p_series)
      AND (p_duration IS NULL OR p_duration = '' OR v.duration_bucket = p_duration)
      AND (
        p_enriched IS NULL OR p_enriched = ''
        OR (p_enriched = 'ai' AND v.ai_enriched)
        OR (p_enriched = 'transcript' AND v.has_transcript)
      )
  ),
  lexical AS (
    SELECT
      f.id,
      row_number() OVER (
        ORDER BY
          CASE WHEN ts_query IS NOT NULL THEN ts_rank(f.search_vector, ts_query) ELSE 0 END DESC,
          f.published_at DESC NULLS LAST,
          f.title
      ) AS rank
    FROM filtered f
    WHERE (ts_query IS NOT NULL AND f.search_vector @@ ts_query)
      OR public.fn_unaccent(f.title) ILIKE '%' || folded || '%'
      OR public.fn_unaccent(coalesce(f.series_title, '')) ILIKE '%' || folded || '%'
      OR public.fn_unaccent(coalesce(f.summary, '')) ILIKE '%' || folded || '%'
      OR public.fn_unaccent(array_to_string(f.scripture_refs, ' ')) ILIKE '%' || folded || '%'
  ),
  semantic AS (
    SELECT
      ranked.id,
      ranked.rank
    FROM (
      SELECT
        f.id,
        row_number() OVER (ORDER BY f.embedding <=> query_vec, f.id) AS rank
      FROM filtered f
      WHERE f.embedding IS NOT NULL
      ORDER BY f.embedding <=> query_vec, f.id
      LIMIT semantic_pool
    ) ranked
  ),
  fused AS (
    SELECT
      coalesce(l.id, s.id) AS id,
      coalesce(1.0 / (rrf_k + l.rank), 0) + coalesce(1.0 / (rrf_k + s.rank), 0) AS score
    FROM lexical l
    FULL OUTER JOIN semantic s ON s.id = l.id
  )
  SELECT count(*) INTO total FROM fused;

  -- Keep the page as ids, then call video_to_json on public.videos rows.
  -- A CTE/subquery `SELECT v.*` yields an anonymous record; passing that
  -- record into video_to_json(public.videos) fails with
  -- "cannot cast type record to videos".
  WITH filtered AS (
    SELECT
      v.id,
      v.embedding,
      v.search_vector,
      v.duration,
      v.view_count,
      v.published_at,
      v.channel_order,
      v.title,
      v.series_title,
      v.summary,
      v.scripture_refs
    FROM public.videos v
    WHERE (p_topic IS NULL OR p_topic = '' OR p_topic = ANY (v.topics))
      AND (p_format IS NULL OR p_format = '' OR v.format = p_format)
      AND (p_series IS NULL OR p_series = '' OR v.series_id = p_series)
      AND (p_duration IS NULL OR p_duration = '' OR v.duration_bucket = p_duration)
      AND (
        p_enriched IS NULL OR p_enriched = ''
        OR (p_enriched = 'ai' AND v.ai_enriched)
        OR (p_enriched = 'transcript' AND v.has_transcript)
      )
  ),
  lexical AS (
    SELECT
      f.id,
      row_number() OVER (
        ORDER BY
          CASE WHEN ts_query IS NOT NULL THEN ts_rank(f.search_vector, ts_query) ELSE 0 END DESC,
          f.published_at DESC NULLS LAST,
          f.title
      ) AS rank
    FROM filtered f
    WHERE (ts_query IS NOT NULL AND f.search_vector @@ ts_query)
      OR public.fn_unaccent(f.title) ILIKE '%' || folded || '%'
      OR public.fn_unaccent(coalesce(f.series_title, '')) ILIKE '%' || folded || '%'
      OR public.fn_unaccent(coalesce(f.summary, '')) ILIKE '%' || folded || '%'
      OR public.fn_unaccent(array_to_string(f.scripture_refs, ' ')) ILIKE '%' || folded || '%'
  ),
  semantic AS (
    SELECT
      ranked.id,
      ranked.rank
    FROM (
      SELECT
        f.id,
        row_number() OVER (ORDER BY f.embedding <=> query_vec, f.id) AS rank
      FROM filtered f
      WHERE f.embedding IS NOT NULL
      ORDER BY f.embedding <=> query_vec, f.id
      LIMIT semantic_pool
    ) ranked
  ),
  fused AS (
    SELECT
      coalesce(l.id, s.id) AS id,
      coalesce(1.0 / (rrf_k + l.rank), 0) + coalesce(1.0 / (rrf_k + s.rank), 0) AS score
    FROM lexical l
    FULL OUTER JOIN semantic s ON s.id = l.id
  ),
  page AS (
    SELECT
      fused.id,
      row_number() OVER (
        ORDER BY
          CASE
            WHEN coalesce(p_sort, 'newest') = 'newest' THEN fused.score
            ELSE 0
          END DESC,
          CASE WHEN coalesce(p_sort, 'newest') = 'longest' THEN f.duration END DESC NULLS LAST,
          CASE WHEN coalesce(p_sort, 'newest') = 'views' THEN f.view_count END DESC NULLS LAST,
          CASE WHEN coalesce(p_sort, 'newest') NOT IN ('longest', 'views', 'newest') THEN f.published_at END DESC NULLS LAST,
          fused.score DESC,
          f.published_at DESC NULLS LAST,
          f.channel_order ASC NULLS LAST,
          f.title
      ) AS ord
    FROM fused
    JOIN filtered f ON f.id = fused.id
    ORDER BY
      CASE
        WHEN coalesce(p_sort, 'newest') = 'newest' THEN fused.score
        ELSE 0
      END DESC,
      CASE WHEN coalesce(p_sort, 'newest') = 'longest' THEN f.duration END DESC NULLS LAST,
      CASE WHEN coalesce(p_sort, 'newest') = 'views' THEN f.view_count END DESC NULLS LAST,
      CASE WHEN coalesce(p_sort, 'newest') NOT IN ('longest', 'views', 'newest') THEN f.published_at END DESC NULLS LAST,
      fused.score DESC,
      f.published_at DESC NULLS LAST,
      f.channel_order ASC NULLS LAST,
      f.title
    OFFSET page_offset
    LIMIT page_limit
  )
  SELECT coalesce(jsonb_agg(public.video_to_json(v) ORDER BY page.ord), '[]'::jsonb)
  INTO payload
  FROM page
  JOIN public.videos v ON v.id = page.id;

  RETURN jsonb_build_object(
    'total', total,
    'limit', page_limit,
    'offset', page_offset,
    'videos', payload,
    'mode', 'hybrid'
  );
END;
$$;

GRANT EXECUTE ON FUNCTION public.parse_embedding(text) TO anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.hybrid_search_videos(text, text, text, text, text, text, text, text, integer, integer) TO anon, authenticated, service_role;
GRANT ALL PRIVILEGES ON FUNCTION public.parse_embedding(text) TO service_role;
GRANT ALL PRIVILEGES ON FUNCTION public.hybrid_search_videos(text, text, text, text, text, text, text, text, integer, integer) TO service_role;
