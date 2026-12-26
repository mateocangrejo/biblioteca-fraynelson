import type { Catalog, LibraryState, Video } from "../types";
import {
  featuredSeries,
  HOME_FORMAT_RAILS,
  HOME_TOPIC_RAILS,
  pickHero,
  resolveVideos,
  videosForFormat,
  videosForTopic,
} from "../lib/browse";
import { formatDuration } from "../lib/format";
import { Rail } from "../components/Rail";
import { SeriesCard, VideoCard } from "../components/VideoCard";
import { IconPlay, IconPlus } from "../components/Icons";
import { Thumb } from "../components/Thumb";

export function HomeView({
  catalog,
  library,
  onOpenVideo,
  onOpenSeries,
  onBrowseFormat,
  onBrowseTopic,
  onBrowseSeries,
  onOpenLibrary,
  onToggleSaved,
}: {
  catalog: Catalog;
  library: LibraryState;
  onOpenVideo: (video: Video) => void;
  onOpenSeries: (id: string) => void;
  onBrowseFormat: (id: string) => void;
  onBrowseTopic: (id: string) => void;
  onBrowseSeries: () => void;
  onOpenLibrary: () => void;
  onToggleSaved: (id: string) => void;
}) {
  const hero = pickHero(catalog);
  const continueWatching = resolveVideos(
    catalog,
    library.history.map((entry) => entry.id),
  );
  const saved = resolveVideos(catalog, library.saved);
  const series = featuredSeries(catalog);
  const heroSaved = hero.video ? library.saved.includes(hero.video.id) : false;

  return (
    <div className="home-view">
      {hero.video && (
        <section className="hero-banner">
          <div
            className="hero-backdrop"
            style={{ backgroundImage: `url(${hero.series?.cover ?? hero.video.thumbnail})` }}
          />
          <div className="hero-scrim" />
          <div className="hero-copy">
            <p className="eyebrow">Destacado · {hero.video.formatLabel}</p>
            <h1>{hero.series?.title ?? hero.video.title}</h1>
            <p className="hero-sub">
              {hero.series
                ? `${hero.series.episodeCount} episodios · ${hero.video.title}`
                : hero.video.title}
            </p>
            <div className="pills">
              <span className="pill format">{hero.video.formatLabel}</span>
              {hero.video.topicLabels.map((label) => (
                <span key={label} className="pill">
                  {label}
                </span>
              ))}
              <span className="pill">{formatDuration(hero.video.duration)}</span>
            </div>
            <div className="hero-actions">
              <button type="button" className="btn gold" onClick={() => onOpenVideo(hero.video!)}>
                <IconPlay />
                Reproducir
              </button>
              <button type="button" className="btn ghost" onClick={() => onToggleSaved(hero.video!.id)}>
                <IconPlus />
                {heroSaved ? "En Mi Lista" : "Mi Lista"}
              </button>
              {hero.series && (
                <button type="button" className="btn ghost" onClick={() => onOpenSeries(hero.series!.id)}>
                  Ver serie
                </button>
              )}
            </div>
          </div>
          <div className="hero-art">
            <Thumb src={hero.series?.cover ?? hero.video.thumbnail} />
          </div>
        </section>
      )}

      <div className="home-rails">
        {continueWatching.length > 0 && (
          <Rail title="Continuar viendo" onSeeAll={onOpenLibrary}>
            {continueWatching.map((video) => (
              <VideoCard
                key={video.id}
                video={video}
                onOpen={onOpenVideo}
                watched={library.watched.includes(video.id)}
                saved={library.saved.includes(video.id)}
                compact
              />
            ))}
          </Rail>
        )}

        {saved.length > 0 && (
          <Rail title="Mi Lista" onSeeAll={onOpenLibrary}>
            {saved.map((video) => (
              <VideoCard
                key={video.id}
                video={video}
                onOpen={onOpenVideo}
                watched={library.watched.includes(video.id)}
                saved
                compact
              />
            ))}
          </Rail>
        )}

        <Rail title="Cursos y Series destacadas" onSeeAll={onBrowseSeries}>
          {series.map((item) => (
            <SeriesCard
              key={item.id}
              title={item.title}
              cover={item.cover}
              episodeCount={item.episodeCount}
              onOpen={() => onOpenSeries(item.id)}
            />
          ))}
        </Rail>

        {HOME_FORMAT_RAILS.map((rail) => (
          <Rail key={rail.format} title={rail.title} onSeeAll={() => onBrowseFormat(rail.format)}>
            {videosForFormat(catalog, rail.format).map((video) => (
              <VideoCard
                key={video.id}
                video={video}
                onOpen={onOpenVideo}
                watched={library.watched.includes(video.id)}
                saved={library.saved.includes(video.id)}
                compact
              />
            ))}
          </Rail>
        ))}

        {HOME_TOPIC_RAILS.map((rail) => (
          <Rail key={rail.topic} title={rail.title} onSeeAll={() => onBrowseTopic(rail.topic)}>
            {videosForTopic(catalog, rail.topic).map((video) => (
              <VideoCard
                key={video.id}
                video={video}
                onOpen={onOpenVideo}
                watched={library.watched.includes(video.id)}
                saved={library.saved.includes(video.id)}
                compact
              />
            ))}
          </Rail>
        ))}
      </div>
    </div>
  );
}
