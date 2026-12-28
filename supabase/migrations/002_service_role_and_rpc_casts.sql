-- Patch for projects that already applied the first version of 001_initial.sql.
-- Grants service_role table access and replaces RPCs that passed anonymous
-- subquery/CTE records into public.video_to_json(public.videos).

CREATE OR REPLACE FUNCTION public.search_videos(
  p_query text DEFAULT '',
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
SET search_path = public
AS $$
DECLARE
  cleaned text := trim(coalesce(p_query, ''));
  folded text := public.fn_unaccent(cleaned);
  ts_query tsquery;
  total integer;
  payload jsonb;
  page_limit integer := greatest(1, least(coalesce(p_limit, 48), 100));
  page_offset integer := greatest(0, coalesce(p_offset, 0));
BEGIN
  IF cleaned <> '' THEN
    ts_query := websearch_to_tsquery('spanish', folded);
  END IF;

  WITH filtered AS (
    SELECT v.id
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
      AND (
        cleaned = ''
        OR (ts_query IS NOT NULL AND v.search_vector @@ ts_query)
        OR public.fn_unaccent(v.title) ILIKE '%' || folded || '%'
        OR public.fn_unaccent(coalesce(v.series_title, '')) ILIKE '%' || folded || '%'
        OR public.fn_unaccent(coalesce(v.summary, '')) ILIKE '%' || folded || '%'
        OR public.fn_unaccent(array_to_string(v.scripture_refs, ' ')) ILIKE '%' || folded || '%'
      )
  )
  SELECT count(*) INTO total FROM filtered;

  -- Keep the page as ids, then call video_to_json on public.videos rows.
  -- A CTE/subquery `SELECT v.*` yields an anonymous record; passing that
  -- record into video_to_json(public.videos) fails with
  -- "cannot cast type record to videos".
  WITH filtered AS (
    SELECT
      v.id,
      v.search_vector,
      v.duration,
      v.view_count,
      v.published_at,
      v.channel_order,
      v.title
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
      AND (
        cleaned = ''
        OR (ts_query IS NOT NULL AND v.search_vector @@ ts_query)
        OR public.fn_unaccent(v.title) ILIKE '%' || folded || '%'
        OR public.fn_unaccent(coalesce(v.series_title, '')) ILIKE '%' || folded || '%'
        OR public.fn_unaccent(coalesce(v.summary, '')) ILIKE '%' || folded || '%'
        OR public.fn_unaccent(array_to_string(v.scripture_refs, ' ')) ILIKE '%' || folded || '%'
      )
  ),
  page AS (
    SELECT
      f.id,
      row_number() OVER (
        ORDER BY
          CASE
            WHEN cleaned <> '' AND coalesce(p_sort, 'newest') = 'newest' AND ts_query IS NOT NULL
              THEN ts_rank(f.search_vector, ts_query)
            ELSE 0
          END DESC,
          CASE WHEN coalesce(p_sort, 'newest') = 'longest' THEN f.duration END DESC NULLS LAST,
          CASE WHEN coalesce(p_sort, 'newest') = 'views' THEN f.view_count END DESC NULLS LAST,
          CASE WHEN coalesce(p_sort, 'newest') NOT IN ('longest', 'views') THEN f.published_at END DESC NULLS LAST,
          f.channel_order ASC NULLS LAST,
          f.title
      ) AS ord
    FROM filtered f
    ORDER BY
      CASE
        WHEN cleaned <> '' AND coalesce(p_sort, 'newest') = 'newest' AND ts_query IS NOT NULL
          THEN ts_rank(f.search_vector, ts_query)
        ELSE 0
      END DESC,
      CASE WHEN coalesce(p_sort, 'newest') = 'longest' THEN f.duration END DESC NULLS LAST,
      CASE WHEN coalesce(p_sort, 'newest') = 'views' THEN f.view_count END DESC NULLS LAST,
      CASE WHEN coalesce(p_sort, 'newest') NOT IN ('longest', 'views') THEN f.published_at END DESC NULLS LAST,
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
    'videos', payload
  );
END;
$$;

CREATE OR REPLACE FUNCTION public.home_snapshot()
RETURNS jsonb
LANGUAGE plpgsql
STABLE
SECURITY INVOKER
SET search_path = public
AS $$
DECLARE
  hero_series public.series%ROWTYPE;
  hero_video public.videos%ROWTYPE;
BEGIN
  SELECT * INTO hero_series
  FROM public.series
  WHERE id = 'eclesiologia-2026-ii'
  LIMIT 1;

  IF NOT FOUND THEN
    SELECT * INTO hero_series
    FROM public.series
    ORDER BY episode_count DESC, title
    LIMIT 1;
  END IF;

  IF hero_series.id IS NOT NULL THEN
    SELECT v.* INTO hero_video
    FROM public.videos v
    WHERE v.id = hero_series.video_ids[1]
    LIMIT 1;

    IF hero_video.id IS NULL THEN
      SELECT v.* INTO hero_video
      FROM public.videos v
      WHERE v.series_id = hero_series.id
      ORDER BY v.episode NULLS LAST, v.title
      LIMIT 1;
    END IF;
  END IF;

  IF hero_video.id IS NULL THEN
    SELECT * INTO hero_video
    FROM public.videos
    WHERE coalesce(duration, 0) >= 1800
    ORDER BY view_count DESC NULLS LAST
    LIMIT 1;
  END IF;

  IF hero_video.id IS NULL THEN
    SELECT * INTO hero_video
    FROM public.videos
    ORDER BY published_at DESC NULLS LAST
    LIMIT 1;
  END IF;

  RETURN jsonb_build_object(
    'heroSeries', CASE WHEN hero_series.id IS NULL THEN NULL ELSE jsonb_build_object(
      'id', hero_series.id,
      'title', hero_series.title,
      'videoIds', to_jsonb(hero_series.video_ids),
      'episodeCount', hero_series.episode_count,
      'topics', to_jsonb(hero_series.topics),
      'format', hero_series.format,
      'cover', hero_series.cover
    ) END,
    'heroVideo', CASE WHEN hero_video.id IS NULL THEN NULL ELSE public.video_to_json(hero_video) END,
    'featuredSeries', coalesce((
      SELECT jsonb_agg(featured.item ORDER BY featured.episode_count DESC, featured.title)
      FROM (
        SELECT
          jsonb_build_object(
            'id', s.id,
            'title', s.title,
            'videoIds', to_jsonb(s.video_ids),
            'episodeCount', s.episode_count,
            'topics', to_jsonb(s.topics),
            'format', s.format,
            'cover', s.cover
          ) AS item,
          s.episode_count,
          s.title
        FROM public.series s
        ORDER BY s.episode_count DESC, s.title
        LIMIT 16
      ) featured
    ), '[]'::jsonb),
    'formatRails', jsonb_build_object(
      'la-gracia', coalesce((
        SELECT jsonb_agg(rail.item ORDER BY rail.published_at DESC NULLS LAST)
        FROM (
          SELECT public.video_to_json(v) AS item, v.published_at
          FROM public.videos v
          WHERE v.format = 'la-gracia'
          ORDER BY v.published_at DESC NULLS LAST
          LIMIT 18
        ) rail
      ), '[]'::jsonb),
      'te-responde', coalesce((
        SELECT jsonb_agg(rail.item ORDER BY rail.published_at DESC NULLS LAST)
        FROM (
          SELECT public.video_to_json(v) AS item, v.published_at
          FROM public.videos v
          WHERE v.format = 'te-responde'
          ORDER BY v.published_at DESC NULLS LAST
          LIMIT 18
        ) rail
      ), '[]'::jsonb),
      'exegesis-simple', coalesce((
        SELECT jsonb_agg(rail.item ORDER BY rail.published_at DESC NULLS LAST)
        FROM (
          SELECT public.video_to_json(v) AS item, v.published_at
          FROM public.videos v
          WHERE v.format = 'exegesis-simple'
          ORDER BY v.published_at DESC NULLS LAST
          LIMIT 18
        ) rail
      ), '[]'::jsonb)
    ),
    'topicRails', jsonb_build_object(
      'sanacion', coalesce((
        SELECT jsonb_agg(rail.item ORDER BY rail.published_at DESC NULLS LAST)
        FROM (
          SELECT public.video_to_json(v) AS item, v.published_at
          FROM public.videos v
          WHERE 'sanacion' = ANY (v.topics)
          ORDER BY v.published_at DESC NULLS LAST
          LIMIT 18
        ) rail
      ), '[]'::jsonb),
      'biblia', coalesce((
        SELECT jsonb_agg(rail.item ORDER BY rail.published_at DESC NULLS LAST)
        FROM (
          SELECT public.video_to_json(v) AS item, v.published_at
          FROM public.videos v
          WHERE 'biblia' = ANY (v.topics)
          ORDER BY v.published_at DESC NULLS LAST
          LIMIT 18
        ) rail
      ), '[]'::jsonb),
      'filosofia', coalesce((
        SELECT jsonb_agg(rail.item ORDER BY rail.published_at DESC NULLS LAST)
        FROM (
          SELECT public.video_to_json(v) AS item, v.published_at
          FROM public.videos v
          WHERE 'filosofia' = ANY (v.topics)
          ORDER BY v.published_at DESC NULLS LAST
          LIMIT 18
        ) rail
      ), '[]'::jsonb),
      'teologia', coalesce((
        SELECT jsonb_agg(rail.item ORDER BY rail.published_at DESC NULLS LAST)
        FROM (
          SELECT public.video_to_json(v) AS item, v.published_at
          FROM public.videos v
          WHERE 'teologia' = ANY (v.topics)
          ORDER BY v.published_at DESC NULLS LAST
          LIMIT 18
        ) rail
      ), '[]'::jsonb)
    )
  );
END;
$$;

CREATE OR REPLACE FUNCTION public.related_videos(p_video_id text, p_limit integer DEFAULT 10)
RETURNS jsonb
LANGUAGE plpgsql
STABLE
SECURITY INVOKER
SET search_path = public
AS $$
DECLARE
  current public.videos%ROWTYPE;
BEGIN
  SELECT * INTO current FROM public.videos WHERE id = p_video_id;
  IF current.id IS NULL THEN
    RETURN '[]'::jsonb;
  END IF;

  RETURN coalesce((
    SELECT jsonb_agg(public.video_to_json(v) ORDER BY ranked.score DESC, ranked.views DESC)
    FROM (
      SELECT
        v.id,
        (
          CASE WHEN current.series_id IS NOT NULL AND v.series_id = current.series_id THEN 8 ELSE 0 END
          + CASE WHEN v.format = current.format THEN 3 ELSE 0 END
          + 2 * (
            SELECT count(*) FROM unnest(v.topics) topic WHERE topic = ANY (current.topics)
          )
          + 3 * (
            SELECT count(*) FROM unnest(v.scripture_refs) ref WHERE ref = ANY (current.scripture_refs)
          )
        ) AS score,
        coalesce(v.view_count, 0) AS views
      FROM public.videos v
      WHERE v.id <> current.id
        AND (
          (current.series_id IS NOT NULL AND v.series_id = current.series_id)
          OR v.format = current.format
          OR v.topics && current.topics
        )
      ORDER BY score DESC, views DESC
      LIMIT greatest(1, least(coalesce(p_limit, 10), 24))
    ) ranked
    JOIN public.videos v ON v.id = ranked.id
    WHERE ranked.score > 0
  ), '[]'::jsonb);
END;
$$;

-- service_role writes the catalog from GitHub Actions / scripts/sync_supabase.py.
GRANT USAGE ON SCHEMA public TO service_role;
GRANT ALL PRIVILEGES ON TABLE
  public.formats,
  public.topics,
  public.series,
  public.videos,
  public.video_transcripts,
  public.catalog_meta
TO service_role;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO service_role;
GRANT ALL PRIVILEGES ON ALL FUNCTIONS IN SCHEMA public TO service_role;

GRANT EXECUTE ON FUNCTION public.search_videos(text, text, text, text, text, text, text, integer, integer) TO anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.home_snapshot() TO anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.related_videos(text, integer) TO anon, authenticated, service_role;
