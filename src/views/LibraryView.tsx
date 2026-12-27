import { useEffect, useState } from "react";
import type { Catalog, LibraryState, Video } from "../types";
import { loadVideosByIds } from "../lib/data";
import { VideoCard } from "../components/VideoCard";

export function LibraryView({
  catalog,
  library,
  onOpenVideo,
  onBrowse,
}: {
  catalog: Catalog;
  library: LibraryState;
  onOpenVideo: (video: Video) => void;
  onBrowse: () => void;
}) {
  const [saved, setSaved] = useState<Video[]>([]);
  const [history, setHistory] = useState<Video[]>([]);
  const [watched, setWatched] = useState<Video[]>([]);

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      loadVideosByIds(library.saved, catalog),
      loadVideosByIds(
        library.history.map((entry) => entry.id),
        catalog,
      ),
      loadVideosByIds(library.watched, catalog),
    ]).then(([nextSaved, nextHistory, nextWatched]) => {
      if (cancelled) return;
      setSaved(nextSaved);
      setHistory(nextHistory);
      setWatched(nextWatched);
    });
    return () => {
      cancelled = true;
    };
  }, [catalog, library]);

  return (
    <section className="page-section">
      <div className="page-head">
        <div>
          <p className="eyebrow">Tu espacio</p>
          <h1>Mi Biblioteca</h1>
          <p>Mi Lista, continuar viendo e historial se guardan en este navegador.</p>
        </div>
      </div>

      <LibraryBlock
        title="Mi Lista"
        empty="Aún no guardaste videos. Usa + Mi Lista en el reproductor o en el destacado de Inicio."
        videos={saved}
        library={library}
        onOpenVideo={onOpenVideo}
        onBrowse={onBrowse}
      />
      <LibraryBlock
        title="Continuar viendo"
        empty="Cuando reproduzcas un video, aparecerá aquí para retomarlo."
        videos={history}
        library={library}
        onOpenVideo={onOpenVideo}
        onBrowse={onBrowse}
      />
      <LibraryBlock
        title="Vistos"
        empty="Marca un video como visto desde el reproductor para llevar el registro."
        videos={watched}
        library={library}
        onOpenVideo={onOpenVideo}
        onBrowse={onBrowse}
      />
    </section>
  );
}

function LibraryBlock({
  title,
  empty,
  videos,
  library,
  onOpenVideo,
  onBrowse,
}: {
  title: string;
  empty: string;
  videos: Video[];
  library: LibraryState;
  onOpenVideo: (video: Video) => void;
  onBrowse: () => void;
}) {
  return (
    <section className="library-block">
      <div className="rail-head">
        <h2>{title}</h2>
        <span className="muted">{videos.length}</span>
      </div>
      {videos.length === 0 ? (
        <div className="empty-panel">
          <p>{empty}</p>
          <button type="button" className="btn gold" onClick={onBrowse}>
            Explorar el catálogo
          </button>
        </div>
      ) : (
        <div className="media-grid">
          {videos.map((video) => (
            <VideoCard
              key={video.id}
              video={video}
              onOpen={onOpenVideo}
              watched={library.watched.includes(video.id)}
              saved={library.saved.includes(video.id)}
            />
          ))}
        </div>
      )}
    </section>
  );
}
