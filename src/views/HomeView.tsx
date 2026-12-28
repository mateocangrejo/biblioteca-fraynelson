import type { LibraryState, Video } from "../types";
import { HOME_FORMAT_RAILS, HOME_TOPIC_RAILS } from "../lib/browse";
import type { HomeSnapshot } from "../lib/data";
import { formatDuration } from "../lib/format";
import { Rail } from "../components/Rail";
import { SeriesCard, VideoCard } from "../components/VideoCard";
import { IconPlay, IconPlus } from "../components/Icons";
import { Thumb } from "../components/Thumb";

export function HomeView({
  home,
  continueWatching,
  saved,
  library,
  onOpenVideo,
  onOpenSeries,
  onBrowseFormat,
  onBrowseTopic,
  onBrowseSeries,
  onOpenLibrary,
  onToggleSaved,
}: {
  home: HomeSnapshot;
  continueWatching: Video[];
  saved: Video[];
  library: LibraryState;
  onOpenVideo: (video: Video) => void;
  onOpenSeries: (id: string) => void;
  onBrowseFormat: (id: string) => void;
  onBrowseTopic: (id: string) => void;
  onBrowseSeries: () => void;
  onOpenLibrary: () => void;
  onToggleSaved: (id: string) => void;
}) {
  const heroVideo = home.heroVideo;
  const heroSeries = home.heroSeries;
  const heroSaved = heroVideo ? library.saved.includes(heroVideo.id) : false;

  return (
    <div className="home-view">
      {heroVideo && (
        <section className="hero-banner">
          <div
            className="hero-backdrop"
            style={{ backgroundImage: `url(${heroSeries?.cover ?? heroVideo.thumbnail})` }}
          />
          <div className="hero-scrim" />
          <div className="hero-copy">
            <p className="eyebrow">Destacado · {heroVideo.formatLabel}</p>
            <h1>{heroSeries?.title ?? heroVideo.title}</h1>
            <p className="hero-sub">
              {heroSeries ? `${heroSeries.episodeCount} episodios · ${heroVideo.title}` : heroVideo.title}
            </p>
            <div className="pills">
              <span className="pill format">{heroVideo.formatLabel}</span>
              {heroVideo.topicLabels.map((label) => (
                <span key={label} className="pill">
                  {label}
                </span>
              ))}
              <span className="pill">{formatDuration(heroVideo.duration)}</span>
            </div>
            <div className="hero-actions">
              <button type="button" className="btn gold" onClick={() => onOpenVideo(heroVideo)}>
                <IconPlay />
                Reproducir
              </button>
              <button type="button" className="btn ghost" onClick={() => onToggleSaved(heroVideo.id)}>
                <IconPlus />
                {heroSaved ? "En Mi Lista" : "Mi Lista"}
              </button>
              {heroSeries && (
                <button type="button" className="btn ghost" onClick={() => onOpenSeries(heroSeries.id)}>
                  Ver serie
                </button>
              )}
            </div>
          </div>
          <div className="hero-art">
            <Thumb src={heroSeries?.cover ?? heroVideo.thumbnail} />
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
          {home.featuredSeries.map((item) => (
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
            {(home.formatRails[rail.format] ?? []).map((video) => (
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
            {(home.topicRails[rail.topic] ?? []).map((video) => (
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
