import { useEffect, useMemo, useState, type ReactNode } from "react";
import type { Catalog, Filters, LibraryState, RouteState, Video, ViewId } from "./types";
import { EMPTY_FILTERS } from "./lib/search";
import { loadLibrary, recordWatch, saveLibrary, toggleSaved, toggleWatched } from "./lib/library";
import { applyTheme, loadTheme, saveTheme, type ThemeId } from "./lib/theme";
import { formatNumber } from "./lib/format";
import {
  EXPLORE_PAGE_SIZE,
  loadCatalog,
  loadHomeSnapshot,
  loadVideo,
  searchVideos,
  type HomeSnapshot,
} from "./lib/data";
import { PlayerTheater } from "./components/PlayerTheater";
import { ThemeToggle } from "./components/ThemeToggle";
import { IconHome, IconLibrary, IconSearch, IconSeries, IconTopics } from "./components/Icons";
import { HomeView } from "./views/HomeView";
import { ExploreView } from "./views/ExploreView";
import { SeriesDetail, SeriesIndex } from "./views/SeriesViews";
import { TopicsView } from "./views/TopicsView";
import { LibraryView } from "./views/LibraryView";

const VIEWS: { id: ViewId; label: string; short: string; icon: ReactNode }[] = [
  { id: "inicio", label: "Inicio", short: "Inicio", icon: <IconHome /> },
  { id: "explorar", label: "Explorar", short: "Explorar", icon: <IconSearch /> },
  { id: "series", label: "Series y Cursos", short: "Series", icon: <IconSeries /> },
  { id: "temas", label: "Temas", short: "Temas", icon: <IconTopics /> },
  { id: "biblioteca", label: "Mi Biblioteca", short: "Biblioteca", icon: <IconLibrary /> },
];

const QUICK_FORMATS = [
  { id: "la-gracia", label: "La Gracia" },
  { id: "te-responde", label: "Te responde" },
  { id: "exegesis-simple", label: "Exégesis" },
  { id: "cursos-y-series", label: "Cursos" },
];

function parseHash(prev: RouteState): RouteState {
  const hash = window.location.hash.replace(/^#\/?/, "");
  const [head, tail] = hash.split("/");
  if (head === "video" && tail) return { ...prev, videoId: tail };
  if (head === "serie" && tail) return { view: "series", videoId: null, seriesId: tail, topicId: null };
  if (head === "tema" && tail) return { view: "explorar", videoId: null, seriesId: null, topicId: tail };
  if (head === "catalogo" || head === "explorar") {
    return { view: "explorar", videoId: null, seriesId: null, topicId: null };
  }
  if (head === "series" || head === "temas" || head === "biblioteca" || head === "inicio") {
    return { view: head, videoId: null, seriesId: null, topicId: null };
  }
  return { view: "inicio", videoId: null, seriesId: null, topicId: null };
}

const INITIAL_ROUTE: RouteState = { view: "inicio", videoId: null, seriesId: null, topicId: null };

const EMPTY_HOME: HomeSnapshot = {
  heroSeries: null,
  heroVideo: null,
  featuredSeries: [],
  formatRails: {},
  topicRails: {},
};

export default function App() {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [route, setRoute] = useState<RouteState>(() => parseHash(INITIAL_ROUTE));
  const [filters, setFilters] = useState<Filters>(EMPTY_FILTERS);
  const [library, setLibrary] = useState<LibraryState>(() => loadLibrary());
  const [theme, setTheme] = useState<ThemeId>(() => loadTheme());
  const [activeVideo, setActiveVideo] = useState<Video | null>(null);
  const [home, setHome] = useState<HomeSnapshot>(EMPTY_HOME);
  const [continueWatching, setContinueWatching] = useState<Video[]>([]);
  const [savedVideos, setSavedVideos] = useState<Video[]>([]);
  const [exploreVideos, setExploreVideos] = useState<Video[]>([]);
  const [exploreTotal, setExploreTotal] = useState(0);
  const [explorePage, setExplorePage] = useState(0);
  const [explorePaginated, setExplorePaginated] = useState(false);
  const [exploreSemantic, setExploreSemantic] = useState(false);
  const [exploreLoading, setExploreLoading] = useState(false);
  const [homeReady, setHomeReady] = useState(false);

  useEffect(() => {
    loadCatalog()
      .then((data) => setCatalog(data))
      .catch((err: Error) => setError(err.message));
  }, []);

  useEffect(() => {
    const onHash = () => setRoute((prev) => parseHash(prev));
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    saveLibrary(library);
  }, [library]);

  useEffect(() => {
    applyTheme(theme);
    saveTheme(theme);
  }, [theme]);

  function toggleTheme() {
    setTheme((prev) => (prev === "dark" ? "light" : "dark"));
  }

  useEffect(() => {
    window.scrollTo({ top: 0, left: 0 });
  }, [route.view, route.seriesId, route.topicId]);

  useEffect(() => {
    if (!catalog) return;
    if (route.topicId) {
      setFilters((prev) => ({ ...prev, topic: route.topicId ?? "" }));
    }
    if (route.videoId) {
      let cancelled = false;
      loadVideo(route.videoId, catalog).then((found) => {
        if (cancelled) return;
        setActiveVideo(found);
        if (found) setLibrary((prev) => recordWatch(prev, found.id));
      });
      return () => {
        cancelled = true;
      };
    }
    setActiveVideo(null);
    return undefined;
  }, [catalog, route.topicId, route.videoId]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") closePlayer();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [route.seriesId, route.view]);

  useEffect(() => {
    if (!catalog) return;
    let cancelled = false;
    loadHomeSnapshot(
      catalog,
      library.history.map((entry) => entry.id),
      library.saved,
    )
      .then((payload) => {
        if (cancelled) return;
        setHome(payload.home);
        setContinueWatching(payload.continueWatching);
        setSavedVideos(payload.saved);
        setHomeReady(true);
      })
      .catch((err: Error) => {
        if (!cancelled) setError(err.message);
      });
    return () => {
      cancelled = true;
    };
  }, [catalog, library.history, library.saved]);

  useEffect(() => {
    setExplorePage(0);
  }, [filters]);

  useEffect(() => {
    if (!catalog || route.view !== "explorar") return;
    let cancelled = false;
    setExploreLoading(true);
    const handle = window.setTimeout(() => {
      searchVideos(catalog, filters, explorePage, EXPLORE_PAGE_SIZE)
        .then((page) => {
          if (cancelled) return;
          setExploreVideos(page.videos);
          setExploreTotal(page.total);
          setExplorePaginated(page.paginated);
          setExploreSemantic(Boolean(page.semantic));
        })
        .catch((err: Error) => {
          if (!cancelled) setError(err.message);
        })
        .finally(() => {
          if (!cancelled) setExploreLoading(false);
        });
    }, filters.query ? 280 : 0);
    return () => {
      cancelled = true;
      window.clearTimeout(handle);
    };
  }, [catalog, filters, explorePage, route.view]);

  const videosById = useMemo(() => {
    const map = new Map((catalog?.videos ?? []).map((video) => [video.id, video]));
    for (const video of [...exploreVideos, ...continueWatching, ...savedVideos, home.heroVideo].filter(Boolean)) {
      if (video) map.set(video.id, video);
    }
    if (activeVideo) map.set(activeVideo.id, activeVideo);
    return map;
  }, [catalog, exploreVideos, continueWatching, savedVideos, home.heroVideo, activeVideo]);

  function go(view: ViewId) {
    window.location.hash = view === "inicio" ? "#/" : `#/${view}`;
  }

  function openVideo(video: Video) {
    setLibrary((prev) => recordWatch(prev, video.id));
    setActiveVideo(video);
    window.location.hash = `#/video/${video.id}`;
  }

  function closePlayer() {
    setActiveVideo(null);
    if (window.location.hash.startsWith("#/video/")) {
      if (route.seriesId) window.location.hash = `#/serie/${route.seriesId}`;
      else window.location.hash = route.view === "inicio" ? "#/" : `#/${route.view}`;
    }
  }

  function openSeries(seriesId: string) {
    setActiveVideo(null);
    window.location.hash = `#/serie/${seriesId}`;
  }

  function openTopic(topicId: string) {
    setFilters({ ...EMPTY_FILTERS, topic: topicId });
    window.location.hash = `#/tema/${topicId}`;
  }

  function browseFormat(format: string) {
    setFilters({ ...EMPTY_FILTERS, format });
    go("explorar");
  }

  function browseTopic(topic: string) {
    setFilters({ ...EMPTY_FILTERS, topic });
    go("explorar");
  }

  function onSearch(query: string) {
    setFilters((prev) => ({ ...prev, query }));
    if (route.view !== "explorar" && query.trim()) go("explorar");
  }

  function onFilters(next: Filters) {
    setFilters(next);
  }

  if (error) {
    return (
      <main className="status-screen">
        <p>{error}</p>
      </main>
    );
  }

  if (!catalog || !homeReady) {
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
    <div className={activeVideo ? "app-shell theater-open" : "app-shell"}>
      <aside className="sidebar">
        <button className="brand" onClick={() => go("inicio")} type="button">
          <span className="brand-mark">OP</span>
          <span>
            <strong>Biblioteca</strong>
            <small>Fray Nelson, OP</small>
          </span>
        </button>
        <nav className="side-nav">
          {VIEWS.map((view) => (
            <button
              key={view.id}
              type="button"
              className={route.view === view.id ? "side-link active" : "side-link"}
              onClick={() => go(view.id)}
            >
              {view.icon}
              {view.label}
            </button>
          ))}
        </nav>
        <div className="side-foot">
          <ThemeToggle theme={theme} onToggle={toggleTheme} />
          <p>{formatNumber(catalog.stats.videos)} videos reales</p>
          <a href={catalog.channel.url} target="_blank" rel="noreferrer">
            @{catalog.channel.handle.replace(/^@/, "")}
          </a>
        </div>
      </aside>

      <div className="app-main">
        <header className="topbar">
          <button className="brand mobile-brand" onClick={() => go("inicio")} type="button">
            <span className="brand-mark">OP</span>
            <strong>Biblioteca</strong>
          </button>
          <label className="search-box">
            <IconSearch />
            <span className="sr-only">Buscar</span>
            <input
              value={filters.query}
              onChange={(event) => onSearch(event.target.value)}
              placeholder="Pregunta o busca: ansiedad, perdón, Juan 3…"
            />
          </label>
          <ThemeToggle theme={theme} onToggle={toggleTheme} compact />
          <div className="quick-chips">
            {QUICK_FORMATS.map((chip) => (
              <button
                key={chip.id}
                type="button"
                className={filters.format === chip.id ? "chip active" : "chip"}
                onClick={() => browseFormat(chip.id)}
              >
                {chip.label}
              </button>
            ))}
            {(catalog.stats.aiEnriched ?? 0) > 0 && (
              <button
                type="button"
                className={filters.enriched === "ai" ? "chip active" : "chip"}
                onClick={() => {
                  setFilters({ ...EMPTY_FILTERS, query: filters.query, enriched: filters.enriched === "ai" ? "" : "ai" });
                  go("explorar");
                }}
              >
                Ficha IA
              </button>
            )}
          </div>
        </header>

        <main>
          {route.view === "inicio" && (
            <HomeView
              home={home}
              continueWatching={continueWatching}
              saved={savedVideos}
              library={library}
              onOpenVideo={openVideo}
              onOpenSeries={openSeries}
              onBrowseFormat={browseFormat}
              onBrowseTopic={browseTopic}
              onBrowseSeries={() => go("series")}
              onOpenLibrary={() => go("biblioteca")}
              onToggleSaved={(id) => setLibrary((prev) => toggleSaved(prev, id))}
            />
          )}

          {route.view === "explorar" && (
            <ExploreView
              catalog={catalog}
              filters={filters}
              videos={exploreVideos}
              total={exploreTotal}
              page={explorePage}
              pageSize={EXPLORE_PAGE_SIZE}
              paginated={explorePaginated}
              semantic={exploreSemantic}
              loading={exploreLoading}
              library={library}
              onFilters={onFilters}
              onPage={setExplorePage}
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
              library={library}
              onBack={() => go("series")}
              onOpenVideo={openVideo}
            />
          )}

          {route.view === "temas" && <TopicsView catalog={catalog} onOpenTopic={openTopic} />}

          {route.view === "biblioteca" && (
            <LibraryView
              catalog={catalog}
              library={library}
              onOpenVideo={openVideo}
              onBrowse={() => go("explorar")}
            />
          )}
        </main>
      </div>

      <nav className="nav-mobile">
        {VIEWS.map((view) => (
          <button
            key={view.id}
            type="button"
            className={route.view === view.id ? "active" : ""}
            onClick={() => go(view.id)}
          >
            {view.icon}
            <span>{view.short}</span>
          </button>
        ))}
      </nav>

      {activeVideo && (
        <PlayerTheater
          catalog={catalog}
          video={videosById.get(activeVideo.id) ?? activeVideo}
          library={library}
          onClose={closePlayer}
          onOpenVideo={openVideo}
          onOpenSeries={openSeries}
          onToggleSaved={(id) => setLibrary((prev) => toggleSaved(prev, id))}
          onToggleWatched={(id) => setLibrary((prev) => toggleWatched(prev, id))}
          onSearchScripture={(ref) => {
            setActiveVideo(null);
            setFilters({ ...EMPTY_FILTERS, query: ref });
            window.location.hash = "#/explorar";
          }}
          theme={theme}
          onToggleTheme={toggleTheme}
        />
      )}
    </div>
  );
}
