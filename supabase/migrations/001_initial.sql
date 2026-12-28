-- Biblioteca Fray Nelson · esquema inicial para Supabase (plan gratuito).
-- Metadatos y fichas IA viven en `videos`; las transcripciones se cargan
-- bajo demanda desde `video_transcripts` para no inflar cada listado.

CREATE SCHEMA IF NOT EXISTS extensions;
CREATE EXTENSION IF NOT EXISTS unaccent WITH SCHEMA extensions;

CREATE OR REPLACE FUNCTION public.fn_unaccent(input text)
RETURNS text
LANGUAGE plpgsql
IMMUTABLE
PARALLEL SAFE
AS $$
BEGIN
  IF input IS NULL THEN
    RETURN '';
  END IF;
  BEGIN
    RETURN extensions.unaccent(input);
  EXCEPTION
    WHEN undefined_function OR invalid_schema_name THEN
      BEGIN
        RETURN public.unaccent(input);
      EXCEPTION
        WHEN undefined_function THEN
          RETURN input;
      END;
  END;
END;
$$;

CREATE TABLE IF NOT EXISTS public.formats (
  id text PRIMARY KEY,
  label text NOT NULL,
  blurb text NOT NULL DEFAULT '',
  sort_order integer NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS public.topics (
  id text PRIMARY KEY,
  label text NOT NULL,
  blurb text NOT NULL DEFAULT '',
  sort_order integer NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS public.series (
  id text PRIMARY KEY,
  title text NOT NULL,
  format text REFERENCES public.formats (id) ON DELETE SET NULL,
  topics text[] NOT NULL DEFAULT '{}',
  cover text,
  episode_count integer NOT NULL DEFAULT 0,
  video_ids text[] NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS public.videos (
  id text PRIMARY KEY,
  title text NOT NULL,
  duration integer,
  duration_bucket text NOT NULL DEFAULT 'medios',
  view_count bigint,
  published_at date,
  thumbnail text NOT NULL,
  url text NOT NULL,
  embed_url text NOT NULL,
  format text NOT NULL REFERENCES public.formats (id),
  format_label text NOT NULL,
  topics text[] NOT NULL DEFAULT '{}',
  topic_labels text[] NOT NULL DEFAULT '{}',
  primary_topic text,
  tags text[] NOT NULL DEFAULT '{}',
  series_id text REFERENCES public.series (id) ON DELETE SET NULL,
  series_title text,
  episode integer,
  episode_total integer,
  is_short boolean NOT NULL DEFAULT false,
  sources text[] NOT NULL DEFAULT '{}',
  channel_order integer,
  summary text,
  subtopics text[] NOT NULL DEFAULT '{}',
  scripture_refs text[] NOT NULL DEFAULT '{}',
  key_takeaways text[] NOT NULL DEFAULT '{}',
  ai_enriched boolean NOT NULL DEFAULT false,
  has_transcript boolean NOT NULL DEFAULT false,
  transcript_language text,
  transcript_auto_generated boolean,
  search_vector tsvector,
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.video_transcripts (
  video_id text PRIMARY KEY REFERENCES public.videos (id) ON DELETE CASCADE,
  language text NOT NULL DEFAULT 'es',
  is_auto_generated boolean NOT NULL DEFAULT false,
  fetched_at timestamptz,
  segments jsonb NOT NULL DEFAULT '[]'::jsonb,
  full_text text NOT NULL DEFAULT '',
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.catalog_meta (
  id integer PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  generated_at timestamptz,
  channel jsonb NOT NULL DEFAULT '{}'::jsonb,
  channel_videos_approx integer NOT NULL DEFAULT 18500
);

CREATE OR REPLACE FUNCTION public.videos_search_vector_update()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
  NEW.search_vector :=
    setweight(to_tsvector('spanish', public.fn_unaccent(coalesce(NEW.title, ''))), 'A') ||
    setweight(to_tsvector('spanish', public.fn_unaccent(coalesce(NEW.series_title, ''))), 'B') ||
    setweight(to_tsvector('spanish', public.fn_unaccent(coalesce(NEW.summary, ''))), 'B') ||
    setweight(to_tsvector('spanish', public.fn_unaccent(coalesce(array_to_string(NEW.subtopics, ' '), ''))), 'C') ||
    setweight(to_tsvector('spanish', public.fn_unaccent(coalesce(array_to_string(NEW.scripture_refs, ' '), ''))), 'C') ||
    setweight(to_tsvector('spanish', public.fn_unaccent(coalesce(array_to_string(NEW.topic_labels, ' '), ''))), 'C') ||
    setweight(to_tsvector('spanish', public.fn_unaccent(coalesce(NEW.format_label, ''))), 'D') ||
    setweight(to_tsvector('spanish', public.fn_unaccent(coalesce(array_to_string(NEW.tags, ' '), ''))), 'D') ||
    setweight(to_tsvector('spanish', public.fn_unaccent(coalesce(array_to_string(NEW.key_takeaways, ' '), ''))), 'D');
  NEW.updated_at := now();
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS videos_search_vector_tg ON public.videos;
CREATE TRIGGER videos_search_vector_tg
BEFORE INSERT OR UPDATE ON public.videos
FOR EACH ROW
EXECUTE FUNCTION public.videos_search_vector_update();

CREATE INDEX IF NOT EXISTS videos_search_vector_gin ON public.videos USING gin (search_vector);
CREATE INDEX IF NOT EXISTS videos_format_idx ON public.videos (format);
CREATE INDEX IF NOT EXISTS videos_primary_topic_idx ON public.videos (primary_topic);
CREATE INDEX IF NOT EXISTS videos_topics_gin ON public.videos USING gin (topics);
CREATE INDEX IF NOT EXISTS videos_published_at_idx ON public.videos (published_at DESC NULLS LAST);
CREATE INDEX IF NOT EXISTS videos_view_count_idx ON public.videos (view_count DESC NULLS LAST);
CREATE INDEX IF NOT EXISTS videos_duration_idx ON public.videos (duration DESC NULLS LAST);
CREATE INDEX IF NOT EXISTS videos_series_id_idx ON public.videos (series_id);
CREATE INDEX IF NOT EXISTS videos_duration_bucket_idx ON public.videos (duration_bucket);
CREATE INDEX IF NOT EXISTS videos_ai_enriched_idx ON public.videos (ai_enriched) WHERE ai_enriched;
CREATE INDEX IF NOT EXISTS videos_has_transcript_idx ON public.videos (has_transcript) WHERE has_transcript;
CREATE INDEX IF NOT EXISTS series_episode_count_idx ON public.series (episode_count DESC);

CREATE OR REPLACE FUNCTION public.video_to_json(v public.videos)
RETURNS jsonb
LANGUAGE sql
STABLE
AS $$
  SELECT jsonb_strip_nulls(
    jsonb_build_object(
      'id', v.id,
      'title', v.title,
      'duration', v.duration,
      'durationBucket', v.duration_bucket,
      'viewCount', v.view_count,
      'publishedAt', v.published_at,
      'thumbnail', v.thumbnail,
      'url', v.url,
      'embedUrl', v.embed_url,
      'format', v.format,
      'formatLabel', v.format_label,
      'topics', to_jsonb(v.topics),
      'topicLabels', to_jsonb(v.topic_labels),
      'primaryTopic', v.primary_topic,
      'tags', to_jsonb(v.tags),
      'seriesId', v.series_id,
      'seriesTitle', v.series_title,
      'episode', v.episode,
      'episodeTotal', v.episode_total,
      'isShort', v.is_short,
      'sources', to_jsonb(v.sources),
      'channelOrder', v.channel_order,
      'summary', v.summary,
      'subtopics', CASE WHEN coalesce(array_length(v.subtopics, 1), 0) = 0 THEN NULL ELSE to_jsonb(v.subtopics) END,
      'scriptureRefs', CASE WHEN coalesce(array_length(v.scripture_refs, 1), 0) = 0 THEN NULL ELSE to_jsonb(v.scripture_refs) END,
      'keyTakeaways', CASE WHEN coalesce(array_length(v.key_takeaways, 1), 0) = 0 THEN NULL ELSE to_jsonb(v.key_takeaways) END,
      'aiEnriched', CASE WHEN v.ai_enriched THEN true ELSE NULL END,
      'hasTranscript', CASE WHEN v.has_transcript THEN true ELSE NULL END,
      'transcriptLanguage', v.transcript_language,
      'transcriptAutoGenerated', v.transcript_auto_generated
    )
  );
$$;

CREATE OR REPLACE FUNCTION public.catalog_overview()
RETURNS jsonb
LANGUAGE plpgsql
STABLE
SECURITY INVOKER
SET search_path = public
AS $$
DECLARE
  meta public.catalog_meta%ROWTYPE;
  video_count integer;
  ai_count integer;
  transcript_count integer;
BEGIN
  SELECT * INTO meta FROM public.catalog_meta WHERE id = 1;
  SELECT count(*) INTO video_count FROM public.videos;
  SELECT count(*) INTO ai_count FROM public.videos WHERE ai_enriched;
  SELECT count(*) INTO transcript_count FROM public.videos WHERE has_transcript;

  RETURN jsonb_build_object(
    'generatedAt', coalesce(meta.generated_at, now()),
    'channel', coalesce(
      meta.channel,
      jsonb_build_object(
        'id', 'UC8BDeEogqEhK29bVPQeWzKA',
        'handle', '@fraynelson',
        'title', 'fraynelson',
        'url', 'https://www.youtube.com/@fraynelson'
      )
    ),
    'stats', jsonb_build_object(
      'videos', video_count,
      'topics', (SELECT count(*) FROM public.topics t WHERE EXISTS (
        SELECT 1 FROM public.videos v WHERE t.id = ANY (v.topics)
      )),
      'formats', (SELECT count(*) FROM public.formats f WHERE EXISTS (
        SELECT 1 FROM public.videos v WHERE v.format = f.id
      )),
      'series', (SELECT count(*) FROM public.series),
      'channelVideosApprox', coalesce(meta.channel_videos_approx, 18500),
      'aiEnriched', ai_count,
      'withTranscript', transcript_count
    ),
    'formats', coalesce((
      SELECT jsonb_agg(
        jsonb_build_object(
          'id', f.id,
          'label', f.label,
          'blurb', f.blurb,
          'count', (SELECT count(*) FROM public.videos v WHERE v.format = f.id)
        )
        ORDER BY f.sort_order, f.label
      )
      FROM public.formats f
    ), '[]'::jsonb),
    'topics', coalesce((
      SELECT jsonb_agg(
        jsonb_build_object(
          'id', t.id,
          'label', t.label,
          'blurb', t.blurb,
          'count', (SELECT count(*) FROM public.videos v WHERE t.id = ANY (v.topics))
        )
        ORDER BY t.sort_order, t.label
      )
      FROM public.topics t
    ), '[]'::jsonb),
    'series', coalesce((
      SELECT jsonb_agg(
        jsonb_build_object(
          'id', s.id,
          'title', s.title,
          'videoIds', to_jsonb(s.video_ids),
          'episodeCount', s.episode_count,
          'topics', to_jsonb(s.topics),
          'format', s.format,
          'cover', s.cover
        )
        ORDER BY s.episode_count DESC, s.title
      )
      FROM public.series s
    ), '[]'::jsonb)
  );
END;
$$;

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

CREATE OR REPLACE FUNCTION public.get_video(p_id text)
RETURNS jsonb
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = public
AS $$
  SELECT public.video_to_json(v) FROM public.videos v WHERE v.id = p_id;
$$;

CREATE OR REPLACE FUNCTION public.videos_by_ids(p_ids text[])
RETURNS jsonb
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = public
AS $$
  SELECT coalesce(jsonb_agg(public.video_to_json(v) ORDER BY array_position(p_ids, v.id)), '[]'::jsonb)
  FROM public.videos v
  WHERE v.id = ANY (p_ids);
$$;

CREATE OR REPLACE FUNCTION public.series_episodes(p_series_id text)
RETURNS jsonb
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = public
AS $$
  SELECT coalesce(
    (
      SELECT jsonb_agg(public.video_to_json(v) ORDER BY v.episode NULLS LAST, v.title)
      FROM public.videos v
      WHERE v.series_id = p_series_id
    ),
    '[]'::jsonb
  );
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

CREATE OR REPLACE FUNCTION public.get_transcript(p_video_id text)
RETURNS jsonb
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = public
AS $$
  SELECT jsonb_build_object(
    'videoId', t.video_id,
    'language', t.language,
    'isAutoGenerated', t.is_auto_generated,
    'fetchedAt', t.fetched_at,
    'segments', t.segments,
    'fullText', t.full_text
  )
  FROM public.video_transcripts t
  WHERE t.video_id = p_video_id;
$$;

ALTER TABLE public.formats ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.topics ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.series ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.videos ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.video_transcripts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.catalog_meta ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS formats_public_read ON public.formats;
CREATE POLICY formats_public_read ON public.formats FOR SELECT TO anon, authenticated USING (true);

DROP POLICY IF EXISTS topics_public_read ON public.topics;
CREATE POLICY topics_public_read ON public.topics FOR SELECT TO anon, authenticated USING (true);

DROP POLICY IF EXISTS series_public_read ON public.series;
CREATE POLICY series_public_read ON public.series FOR SELECT TO anon, authenticated USING (true);

DROP POLICY IF EXISTS videos_public_read ON public.videos;
CREATE POLICY videos_public_read ON public.videos FOR SELECT TO anon, authenticated USING (true);

DROP POLICY IF EXISTS transcripts_public_read ON public.video_transcripts;
CREATE POLICY transcripts_public_read ON public.video_transcripts FOR SELECT TO anon, authenticated USING (true);

DROP POLICY IF EXISTS catalog_meta_public_read ON public.catalog_meta;
CREATE POLICY catalog_meta_public_read ON public.catalog_meta FOR SELECT TO anon, authenticated USING (true);

REVOKE ALL ON public.formats FROM anon, authenticated;
REVOKE ALL ON public.topics FROM anon, authenticated;
REVOKE ALL ON public.series FROM anon, authenticated;
REVOKE ALL ON public.videos FROM anon, authenticated;
REVOKE ALL ON public.video_transcripts FROM anon, authenticated;
REVOKE ALL ON public.catalog_meta FROM anon, authenticated;

GRANT SELECT ON public.formats TO anon, authenticated;
GRANT SELECT ON public.topics TO anon, authenticated;
GRANT SELECT ON public.series TO anon, authenticated;
GRANT SELECT ON public.videos TO anon, authenticated;
GRANT SELECT ON public.video_transcripts TO anon, authenticated;
GRANT SELECT ON public.catalog_meta TO anon, authenticated;

-- service_role writes the catalog from GitHub Actions / scripts/sync_supabase.py.
-- Without these grants, PostgREST returns HTTP 403 permission denied for table formats.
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

GRANT EXECUTE ON FUNCTION public.fn_unaccent(text) TO anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.video_to_json(public.videos) TO anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.catalog_overview() TO anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.search_videos(text, text, text, text, text, text, text, integer, integer) TO anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.home_snapshot() TO anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.get_video(text) TO anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.videos_by_ids(text[]) TO anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.series_episodes(text) TO anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.related_videos(text, integer) TO anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.get_transcript(text) TO anon, authenticated, service_role;

INSERT INTO public.catalog_meta (id, generated_at, channel, channel_videos_approx)
VALUES (
  1,
  now(),
  jsonb_build_object(
    'id', 'UC8BDeEogqEhK29bVPQeWzKA',
    'handle', '@fraynelson',
    'title', 'fraynelson',
    'url', 'https://www.youtube.com/@fraynelson'
  ),
  18500
)
ON CONFLICT (id) DO NOTHING;
