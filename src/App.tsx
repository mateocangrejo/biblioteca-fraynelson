import { useEffect, useMemo, useState } from "react";
import type { Catalog, Filters, Video, ViewId } from "./types";
import { formatDate, formatDuration, formatNumber, formatViews } from "./lib/format";
import { EMPTY_FILTERS, filterVideos, relatedVideos, seriesEpisodes } from "./lib/search";

const VIEWS: { id: ViewId; label: string }[] = [
  { id: "inicio", label: "Inicio" },
  { id: "catalogo", label: "Catálogo" },
  { id: "series", label: "Series y cursos" },
  { id: "temas", label: "Temas" },
];

function parseHash(): { view: ViewId; videoId: string | null; seriesId: string | null; topicId: string | null } {
  const hash = window.location.hash.replace(/^#\/?/, "");
  const [head, tail] = hash.split("/");
  if (head === "video" && tail) return { view: "catalogo", videoId: tail, seriesId: null, topicId: null };
  if (head === "serie" && tail) return { view: "series", videoId: null, seriesId: tail, topicId: null };
  if (head === "tema" && tail) return { view: "catalogo", videoId: null, seriesId: null, topicId: tail };
  if (head === "catalogo" || head === "series" || head === "temas" || head === "inicio") {
    return { view: head, videoId: null, seriesId: null, topicId: null };
  }
  return { view: "inicio", videoId: null, seriesId: null, topicId: null };
}

export default function App() {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [route, setRoute] = useState(parseHash);
  const [filters, setFilters] = useState<Filters>(EMPTY_FILTERS);
  const [activeVideo, setActiveVideo] = useState<Video | null>(null);

  useEffect(() => {
    fetch("/data/catalog.json")
      .then((res) => {
        if (!res.ok) throw new Error("No se pudo cargar el catálogo.");
        return res.json();
      })
      .then((data: Catalog) => setCatalog(data))
      .catch((err: Error) => setError(err.message));
  }, []);

  useEffect(() => {
    const onHash = () => setRoute(parseHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    if (!catalog) return;
    if (route.topicId) {
      setFilters((prev) => ({ ...prev, topic: route.topicId ?? "" }));
    }
    if (route.videoId) {
      const found = catalog.videos.find((video) => video.id === route.videoId) ?? null;
      setActiveVideo(found);
    }
  }, [catalog, route.topicId, route.videoId]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") closePlayer();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const videosById = useMemo(() => {
    return new Map((catalog?.videos ?? []).map((video) => [video.id, video]));
  }, [catalog]);

  const filtered = useMemo(() => {
    if (!catalog) return [];
    return filterVideos(catalog.videos, filters);
  }, [catalog, filters]);

  function go(view: ViewId) {
    window.location.hash = view === "inicio" ? "#/" : `#/${view}`;
  }

  function openVideo(video: Video) {
    setActiveVideo(video);
    window.location.hash = `#/video/${video.id}`;
  }

  function closePlayer() {
    setActiveVideo(null);
    if (window.location.hash.startsWith("#/video/")) {
      window.location.hash = route.view === "inicio" ? "#/" : `#/${route.view}`;
    }
  }

  function openSeries(seriesId: string) {
    window.location.hash = `#/serie/${seriesId}`;
  }

  function openTopic(topicId: string) {
    setFilters({ ...EMPTY_FILTERS, topic: topicId });
    window.location.hash = `#/tema/${topicId}`;
  }

  if (error) {
    return (
      <main className="status-screen">
        <p>{error}</p>
      </main>
    );
  }

  if (!catalog) {
    return (
      <main className="status-screen">
        <p>Abriendo la biblioteca…</p>
      </main>
    );
  }

  const selectedSeries = route.seriesId
    ? catalog.series.find((series) => series.id === route.seriesId) ?? null
    : null;

  return (
    <div className="app-shell">
      <header className="topbar">
        <button className="brand" onClick={() => go("inicio")} type="button">
          <span className="brand-mark">OP</span>
          <span>
            <strong>Biblioteca Interactiva</strong>
            <small>Fray Nelson Medina, OP</small>
          </span>
        </button>
        <label className="search-box">
          <span className="sr-only">Buscar</span>
          <input
            value={filters.query}
            onChange={(event) => {
              setFilters((prev) => ({ ...prev, query: event.target.value }));
              if (route.view === "inicio") go("catalogo");
            }}
            placeholder="Buscar títulos, series, temas…"
          />
        </label>
        <nav className="nav-desktop">
          {VIEWS.map((view) => (
            <button
              key={view.id}
              type="button"
              className={route.view === view.id ? "nav-link active" : "nav-link"}
              onClick={() => go(view.id)}
            >
              {view.label}
            </button>
          ))}
        </nav>
      </header>

      <main>
        {route.view === "inicio" && (
          <HomeView
            catalog={catalog}
            onOpenVideo={openVideo}
            onOpenTopic={openTopic}
            onOpenSeries={openSeries}
            onBrowseFormat={(format) => {
              setFilters({ ...EMPTY_FILTERS, format });
              go("catalogo");
            }}
            onBrowseAll={() => go("catalogo")}
          />
        )}

        {route.view === "catalogo" && (
          <CatalogView
            catalog={catalog}
            filters={filters}
            videos={filtered}
            onFilters={setFilters}
            onOpenVideo={openVideo}
          />
        )}

        {route.view === "series" && !selectedSeries && (
          <SeriesIndex catalog={catalog} onOpenSeries={openSeries} />
        )}

        {route.view === "series" && selectedSeries && (
          <SeriesDetail
            catalog={catalog}
            seriesId={selectedSeries.id}
            onBack={() => go("series")}
            onOpenVideo={openVideo}
          />
        )}

        {route.view === "temas" && (
          <TopicsView catalog={catalog} onOpenTopic={openTopic} />
        )}
      </main>

      <nav className="nav-mobile">
        {VIEWS.map((view) => (
          <button
            key={view.id}
            type="button"
            className={route.view === view.id ? "active" : ""}
            onClick={() => go(view.id)}
          >
            {view.label}
          </button>
        ))}
      </nav>

      {activeVideo && (
        <PlayerModal
          catalog={catalog}
          video={videosById.get(activeVideo.id) ?? activeVideo}
          onClose={closePlayer}
          onOpenVideo={openVideo}
          onOpenSeries={openSeries}
        />
      )}
    </div>
  );
}

function HomeView({
  catalog,
  onOpenVideo,
  onOpenTopic,
  onOpenSeries,
  onBrowseFormat,
  onBrowseAll,
}: {
  catalog: Catalog;
  onOpenVideo: (video: Video) => void;
  onOpenTopic: (id: string) => void;
  onOpenSeries: (id: string) => void;
  onBrowseFormat: (id: string) => void;
  onBrowseAll: () => void;
}) {
  const recent = catalog.videos.filter((video) => video.channelOrder != null).slice(0, 8);
  const featuredSeries = catalog.series.slice(0, 6);

  return (
    <>
      <section className="hero">
        <p className="eyebrow">Canal @fraynelson · prototipo con datos reales</p>
        <h1>Una biblioteca viva para explorar miles de horas de predicación.</h1>
        <p className="lede">
          Teología, Biblia, oración y vida cristiana organizadas por tema, formato y serie.
          Cada video se reproduce con el reproductor oficial de YouTube.
        </p>
        <div className="hero-actions">
          <button type="button" className="btn primary" onClick={onBrowseAll}>
            Explorar el catálogo
          </button>
          <a className="btn ghost" href={catalog.channel.url} target="_blank" rel="noreferrer">
            Ver el canal
          </a>
        </div>
      </section>

      <section className="stats-grid">
        <StatCard label="Videos indexados" value={formatNumber(catalog.stats.videos)} hint="Muestra real del archivo" />
        <StatCard label="Temas" value={formatNumber(catalog.stats.topics)} hint="Ejes de exploración" />
        <StatCard label="Formatos" value={formatNumber(catalog.stats.formats)} hint="La Gracia, Q&A, cursos…" />
        <StatCard label="Series detectadas" value={formatNumber(catalog.stats.series)} hint="Episodios agrupados" />
      </section>

      <section className="section">
        <div className="section-head">
          <h2>Recién llegados</h2>
          <button type="button" className="text-link" onClick={onBrowseAll}>
            Ver todo
          </button>
        </div>
        <div className="video-grid">
          {recent.map((video) => (
            <VideoCard key={video.id} video={video} onOpen={onOpenVideo} />
          ))}
        </div>
      </section>

      <section className="section">
        <div className="section-head">
          <h2>Formatos del canal</h2>
        </div>
        <div className="format-grid">
          {catalog.formats
            .filter((format) => format.count > 0)
            .map((format) => (
              <button key={format.id} type="button" className="format-card" onClick={() => onBrowseFormat(format.id)}>
                <strong>{format.label}</strong>
                <span>{format.blurb}</span>
                <em>{format.count} videos</em>
              </button>
            ))}
        </div>
      </section>

      <section className="section">
        <div className="section-head">
          <h2>Temas</h2>
        </div>
        <div className="topic-grid">
          {catalog.topics.map((topic) => (
            <button key={topic.id} type="button" className="topic-card" onClick={() => onOpenTopic(topic.id)}>
              <strong>{topic.label}</strong>
              <span>{topic.count} videos</span>
            </button>
          ))}
        </div>
      </section>

      <section className="section">
        <div className="section-head">
          <h2>Series y cursos</h2>
        </div>
        <div className="series-grid">
          {featuredSeries.map((series) => (
            <button key={series.id} type="button" className="series-card" onClick={() => onOpenSeries(series.id)}>
              <img src={series.cover} alt="" />
              <div>
                <strong>{series.title}</strong>
                <span>{series.episodeCount} episodios</span>
              </div>
            </button>
          ))}
        </div>
      </section>
    </>
  );
}

function CatalogView({
  catalog,
  filters,
  videos,
  onFilters,
  onOpenVideo,
}: {
  catalog: Catalog;
  filters: Filters;
  videos: Video[];
  onFilters: (filters: Filters) => void;
  onOpenVideo: (video: Video) => void;
}) {
  return (
    <section className="section catalog-layout">
      <div className="section-head">
        <div>
          <h2>Catálogo</h2>
          <p>{videos.length} videos coinciden con tu búsqueda.</p>
        </div>
      </div>
      <div className="filters">
        <select value={filters.topic} onChange={(e) => onFilters({ ...filters, topic: e.target.value })}>
          <option value="">Todos los temas</option>
          {catalog.topics.map((topic) => (
            <option key={topic.id} value={topic.id}>
              {topic.label}
            </option>
          ))}
        </select>
        <select value={filters.format} onChange={(e) => onFilters({ ...filters, format: e.target.value })}>
          <option value="">Todos los formatos</option>
          {catalog.formats.map((format) => (
            <option key={format.id} value={format.id}>
              {format.label}
            </option>
          ))}
        </select>
        <select value={filters.series} onChange={(e) => onFilters({ ...filters, series: e.target.value })}>
          <option value="">Todas las series</option>
          {catalog.series.map((series) => (
            <option key={series.id} value={series.id}>
              {series.title}
            </option>
          ))}
        </select>
        <select value={filters.duration} onChange={(e) => onFilters({ ...filters, duration: e.target.value })}>
          <option value="">Cualquier duración</option>
          <option value="shorts">Shorts</option>
          <option value="cortos">Cortos (&lt; 15 min)</option>
          <option value="medios">Medios (15–45 min)</option>
          <option value="largos">Largos (45+ min)</option>
        </select>
        <select value={filters.sort} onChange={(e) => onFilters({ ...filters, sort: e.target.value as Filters["sort"] })}>
          <option value="newest">Más recientes</option>
          <option value="longest">Más largos</option>
          <option value="views">Más vistos</option>
        </select>
        <button type="button" className="btn ghost" onClick={() => onFilters(EMPTY_FILTERS)}>
          Limpiar
        </button>
      </div>
      {videos.length === 0 ? (
        <p className="empty">No hay videos con esos filtros. Prueba otra palabra o limpia la búsqueda.</p>
      ) : (
        <div className="video-grid">
          {videos.map((video) => (
            <VideoCard key={video.id} video={video} onOpen={onOpenVideo} />
          ))}
        </div>
      )}
    </section>
  );
}

function SeriesIndex({ catalog, onOpenSeries }: { catalog: Catalog; onOpenSeries: (id: string) => void }) {
  return (
    <section className="section">
      <div className="section-head">
        <div>
          <h2>Series y cursos</h2>
          <p>Entregas agrupadas por título, numeración y listas de reproducción públicas.</p>
        </div>
      </div>
      <div className="series-grid wide">
        {catalog.series.map((series) => (
          <button key={series.id} type="button" className="series-card" onClick={() => onOpenSeries(series.id)}>
            <img src={series.cover} alt="" />
            <div>
              <strong>{series.title}</strong>
              <span>{series.episodeCount} episodios</span>
            </div>
          </button>
        ))}
      </div>
    </section>
  );
}

function SeriesDetail({
  catalog,
  seriesId,
  onBack,
  onOpenVideo,
}: {
  catalog: Catalog;
  seriesId: string;
  onBack: () => void;
  onOpenVideo: (video: Video) => void;
}) {
  const series = catalog.series.find((item) => item.id === seriesId);
  const episodes = seriesEpisodes(catalog, seriesId);
  if (!series) return <p className="empty">No encontramos esa serie.</p>;

  return (
    <section className="section">
      <button type="button" className="text-link" onClick={onBack}>
        ← Todas las series
      </button>
      <div className="section-head">
        <div>
          <h2>{series.title}</h2>
          <p>{series.episodeCount} episodios en orden.</p>
        </div>
      </div>
      <ol className="episode-list">
        {episodes.map((video, index) => (
          <li key={video.id}>
            <button type="button" onClick={() => onOpenVideo(video)}>
              <span className="episode-num">{video.episode ?? index + 1}</span>
              <img src={video.thumbnail} alt="" />
              <span>
                <strong>{video.title}</strong>
                <small>
                  {formatDuration(video.duration)} · {video.formatLabel}
                </small>
              </span>
            </button>
          </li>
        ))}
      </ol>
    </section>
  );
}

function TopicsView({ catalog, onOpenTopic }: { catalog: Catalog; onOpenTopic: (id: string) => void }) {
  return (
    <section className="section">
      <div className="section-head">
        <div>
          <h2>Temas</h2>
          <p>Entra por el eje que quieres estudiar o rezar hoy.</p>
        </div>
      </div>
      <div className="topic-hub">
        {catalog.topics.map((topic) => (
          <button key={topic.id} type="button" className="topic-hub-card" onClick={() => onOpenTopic(topic.id)}>
            <strong>{topic.label}</strong>
            <p>{topic.blurb}</p>
            <span>{topic.count} videos</span>
          </button>
        ))}
      </div>
    </section>
  );
}

function VideoCard({ video, onOpen }: { video: Video; onOpen: (video: Video) => void }) {
  return (
    <button type="button" className="video-card" onClick={() => onOpen(video)}>
      <div className="thumb">
        <img src={video.thumbnail} alt="" loading="lazy" />
        <span className="duration-badge">{formatDuration(video.duration)}</span>
      </div>
      <div className="video-body">
        <h3>{video.title}</h3>
        <div className="pills">
          <span className="pill format">{video.formatLabel}</span>
          {video.topicLabels.slice(0, 2).map((label) => (
            <span key={label} className="pill">
              {label}
            </span>
          ))}
        </div>
      </div>
    </button>
  );
}

function PlayerModal({
  catalog,
  video,
  onClose,
  onOpenVideo,
  onOpenSeries,
}: {
  catalog: Catalog;
  video: Video;
  onClose: () => void;
  onOpenVideo: (video: Video) => void;
  onOpenSeries: (id: string) => void;
}) {
  const episodes = video.seriesId ? seriesEpisodes(catalog, video.seriesId) : [];
  const related = relatedVideos(catalog, video);

  return (
    <div className="modal-backdrop" onClick={onClose} role="presentation">
      <div className="modal" onClick={(event) => event.stopPropagation()} role="dialog" aria-modal="true">
        <div className="modal-head">
          <div>
            <p className="eyebrow">{video.formatLabel}</p>
            <h2>{video.title}</h2>
          </div>
          <button type="button" className="btn ghost" onClick={onClose}>
            Cerrar
          </button>
        </div>
        <div className="player-layout">
          <div>
            <div className="player-frame">
              <iframe
                src={`${video.embedUrl}?rel=0`}
                title={video.title}
                allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
                allowFullScreen
              />
            </div>
            <p className="meta-line">
              {formatDate(video.publishedAt)} · {formatDuration(video.duration)} · {formatViews(video.viewCount)}
            </p>
            <div className="pills">
              <span className="pill format">{video.formatLabel}</span>
              {video.topicLabels.map((label) => (
                <span key={label} className="pill">
                  {label}
                </span>
              ))}
            </div>
            {video.seriesId && video.seriesTitle && (
              <div className="series-switcher">
                <div className="section-head">
                  <h3>{video.seriesTitle}</h3>
                  <button type="button" className="text-link" onClick={() => onOpenSeries(video.seriesId!)}>
                    Ver serie
                  </button>
                </div>
                <div className="episode-chips">
                  {episodes.map((episode, index) => (
                    <button
                      key={episode.id}
                      type="button"
                      className={episode.id === video.id ? "chip active" : "chip"}
                      onClick={() => onOpenVideo(episode)}
                    >
                      {episode.episode ?? index + 1}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
          <aside>
            <h3>Relacionados</h3>
            <div className="related-list">
              {related.map((item) => (
                <button key={item.id} type="button" onClick={() => onOpenVideo(item)}>
                  <img src={item.thumbnail} alt="" />
                  <span>
                    <strong>{item.title}</strong>
                    <small>{item.formatLabel}</small>
                  </span>
                </button>
              ))}
            </div>
            <a className="text-link" href={video.url} target="_blank" rel="noreferrer">
              Abrir en YouTube
            </a>
          </aside>
        </div>
      </div>
    </div>
  );
}

function StatCard({ label, value, hint }: { label: string; value: string; hint: string }) {
  return (
    <article className="stat-card">
      <span>{label}</span>
      <strong>{value}</strong>
      <small>{hint}</small>
    </article>
  );
}
