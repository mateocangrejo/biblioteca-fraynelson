import { useEffect, useState } from "react";
import type { Catalog, LibraryState, Video } from "../types";
import { formatDuration, formatRuntime } from "../lib/format";
import { seriesRuntimeSeconds } from "../lib/browse";
import { loadSeriesEpisodes } from "../lib/data";
import { SeriesCard } from "../components/VideoCard";
import { IconCheck, IconPlay } from "../components/Icons";
import { Thumb } from "../components/Thumb";

export function SeriesIndex({
  catalog,
  onOpenSeries,
}: {
  catalog: Catalog;
  onOpenSeries: (id: string) => void;
}) {
  return (
    <section className="page-section">
      <div className="page-head">
        <div>
          <p className="eyebrow">Colecciones</p>
          <h1>Series y Cursos</h1>
          <p>Entregas agrupadas por título, numeración y listas de reproducción públicas.</p>
        </div>
      </div>
      <div className="series-grid">
        {catalog.series.map((series) => (
          <SeriesCard
            key={series.id}
            title={series.title}
            cover={series.cover}
            episodeCount={series.episodeCount}
            onOpen={() => onOpenSeries(series.id)}
          />
        ))}
      </div>
    </section>
  );
}

export function SeriesDetail({
  catalog,
  seriesId,
  library,
  onBack,
  onOpenVideo,
}: {
  catalog: Catalog;
  seriesId: string;
  library: LibraryState;
  onBack: () => void;
  onOpenVideo: (video: Video) => void;
}) {
  const series = catalog.series.find((item) => item.id === seriesId);
  const [episodes, setEpisodes] = useState<Video[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    loadSeriesEpisodes(seriesId, catalog)
      .then((rows) => {
        if (!cancelled) setEpisodes(rows);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [catalog, seriesId]);

  if (!series) return <p className="empty">No encontramos esa serie.</p>;

  const runtime = seriesRuntimeSeconds(episodes);
  const first = episodes[0];

  return (
    <section className="series-detail">
      <div className="series-hero">
        <div className="series-hero-backdrop" style={{ backgroundImage: `url(${series.cover})` }} />
        <div className="hero-scrim" />
        <button type="button" className="text-link series-back" onClick={onBack}>
          ← Todas las series
        </button>
        <div className="series-hero-body">
          <div className="series-cover">
            <Thumb src={series.cover} />
          </div>
          <div>
            <p className="eyebrow">Serie · {series.episodeCount} episodios</p>
            <h1>{series.title}</h1>
            <p className="hero-sub">
              {series.episodeCount} episodios · {formatRuntime(runtime)}
            </p>
            {first && (
              <div className="hero-actions">
                <button type="button" className="btn gold" onClick={() => onOpenVideo(first)}>
                  <IconPlay />
                  Reproducir desde el inicio
                </button>
              </div>
            )}
          </div>
        </div>
      </div>

      {loading ? (
        <p className="empty">Cargando episodios…</p>
      ) : (
        <ol className="episode-list">
          {episodes.map((video, index) => {
            const watched = library.watched.includes(video.id);
            return (
              <li key={video.id}>
                <button type="button" onClick={() => onOpenVideo(video)}>
                  <span className="episode-num">{video.episode ?? index + 1}</span>
                  <Thumb src={video.thumbnail} />
                  <span className="episode-copy">
                    <strong>{video.title}</strong>
                    <small>
                      {formatDuration(video.duration)} · {video.formatLabel}
                      {watched ? " · Visto" : ""}
                    </small>
                  </span>
                  <span className={watched ? "episode-status watched" : "episode-status"}>
                    {watched ? <IconCheck /> : <IconPlay />}
                  </span>
                </button>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
