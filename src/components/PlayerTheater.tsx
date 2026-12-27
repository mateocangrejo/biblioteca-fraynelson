import { useEffect, useState } from "react";
import type { Catalog, LibraryState, TranscriptFile, Video } from "../types";
import { formatDate, formatDuration, formatViews } from "../lib/format";
import { loadRelatedVideos, loadSeriesEpisodes } from "../lib/data";
import type { ThemeId } from "../lib/theme";
import { loadTranscript } from "../lib/transcripts";
import { IconCheck, IconClose, IconPlus } from "./Icons";
import { ThemeToggle } from "./ThemeToggle";
import { Thumb } from "./Thumb";
import { TranscriptPanel } from "./TranscriptPanel";

export function PlayerTheater({
  catalog,
  video,
  library,
  onClose,
  onOpenVideo,
  onOpenSeries,
  onToggleSaved,
  onToggleWatched,
  onSearchScripture,
  theme,
  onToggleTheme,
}: {
  catalog: Catalog;
  video: Video;
  library: LibraryState;
  onClose: () => void;
  onOpenVideo: (video: Video) => void;
  onOpenSeries: (id: string) => void;
  onToggleSaved: (id: string) => void;
  onToggleWatched: (id: string) => void;
  onSearchScripture: (ref: string) => void;
  theme: ThemeId;
  onToggleTheme: () => void;
}) {
  const saved = library.saved.includes(video.id);
  const watched = library.watched.includes(video.id);
  const [startSeconds, setStartSeconds] = useState(0);
  const [transcript, setTranscript] = useState<TranscriptFile | null>(null);
  const [queue, setQueue] = useState<Video[]>([]);
  const [queueTitle, setQueueTitle] = useState("Relacionados");

  useEffect(() => {
    setStartSeconds(0);
    setTranscript(null);
    let cancelled = false;
    if (video.hasTranscript) {
      loadTranscript(video.id).then((payload) => {
        if (!cancelled) setTranscript(payload);
      });
    }
    const loadQueue = async () => {
      if (video.seriesId) {
        const episodes = await loadSeriesEpisodes(video.seriesId, catalog);
        const remaining = episodes.filter((episode) => episode.id !== video.id);
        if (remaining.length) {
          if (!cancelled) {
            setQueue(remaining);
            setQueueTitle("A continuación");
          }
          return;
        }
      }
      const related = await loadRelatedVideos(video, catalog, 10);
      if (!cancelled) {
        setQueue(related);
        setQueueTitle("Relacionados");
      }
    };
    loadQueue().catch(() => {
      if (!cancelled) {
        setQueue([]);
        setQueueTitle("Relacionados");
      }
    });
    return () => {
      cancelled = true;
    };
  }, [catalog, video]);

  const embedSrc = `${video.embedUrl}?rel=0&autoplay=1${startSeconds > 0 ? `&start=${startSeconds}` : ""}`;

  return (
    <div className="theater" role="dialog" aria-modal="true" aria-label={video.title}>
      <header className="theater-top">
        <button type="button" className="icon-btn" onClick={onClose} aria-label="Cerrar reproductor">
          <IconClose />
        </button>
        <div>
          <p className="eyebrow">{video.formatLabel}</p>
          <h2>{video.title}</h2>
        </div>
        <ThemeToggle theme={theme} onToggle={onToggleTheme} compact />
      </header>

      <div className="theater-layout">
        <div className="theater-main">
          <div className="player-frame">
            <iframe
              key={`${video.id}-${startSeconds}`}
              src={embedSrc}
              title={video.title}
              allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
              allowFullScreen
              referrerPolicy="strict-origin-when-cross-origin"
            />
          </div>
          <div className="theater-meta">
            <p>
              {formatDate(video.publishedAt)} · {formatDuration(video.duration)} · {formatViews(video.viewCount)}
            </p>
            <div className="theater-actions">
              <button
                type="button"
                className={saved ? "btn gold" : "btn ghost"}
                onClick={() => onToggleSaved(video.id)}
              >
                {saved ? <IconCheck /> : <IconPlus />}
                {saved ? "En Mi Lista" : "Mi Lista"}
              </button>
              <button
                type="button"
                className={watched ? "btn gold" : "btn ghost"}
                onClick={() => onToggleWatched(video.id)}
              >
                <IconCheck />
                {watched ? "Visto" : "Marcar como visto"}
              </button>
              {video.seriesId && video.seriesTitle && (
                <button type="button" className="btn ghost" onClick={() => onOpenSeries(video.seriesId!)}>
                  Ver serie
                </button>
              )}
              <a className="btn ghost" href={video.url} target="_blank" rel="noreferrer">
                YouTube
              </a>
            </div>
            <div className="pills">
              <span className="pill format">{video.formatLabel}</span>
              {video.topicLabels.map((label) => (
                <span key={label} className="pill">
                  {label}
                </span>
              ))}
              {(video.subtopics ?? []).map((label) => (
                <span key={label} className="pill">
                  {label}
                </span>
              ))}
            </div>

            {video.summary && (
              <section className="ai-block">
                <p className="eyebrow">Resumen</p>
                <p>{video.summary}</p>
              </section>
            )}

            {(video.keyTakeaways?.length ?? 0) > 0 && (
              <section className="ai-block">
                <p className="eyebrow">Ideas clave</p>
                <ul className="takeaway-list">
                  {video.keyTakeaways!.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </section>
            )}

            {(video.scriptureRefs?.length ?? 0) > 0 && (
              <section className="ai-block">
                <p className="eyebrow">Citas bíblicas</p>
                <div className="pills">
                  {video.scriptureRefs!.map((ref) => (
                    <button key={ref} type="button" className="pill scripture" onClick={() => onSearchScripture(ref)}>
                      {ref}
                    </button>
                  ))}
                </div>
              </section>
            )}

            {transcript && <TranscriptPanel transcript={transcript} onSeek={setStartSeconds} />}
          </div>
        </div>

        <aside className="theater-queue">
          <div className="queue-head">
            <h3>{queueTitle}</h3>
            {video.seriesTitle && <p>{video.seriesTitle}</p>}
          </div>
          <div className="queue-list">
            {queue.map((item, index) => (
              <button key={item.id} type="button" className="queue-item" onClick={() => onOpenVideo(item)}>
                <span className="queue-index">{item.episode ?? index + 1}</span>
                <Thumb src={item.thumbnail} />
                <span>
                  <strong>{item.title}</strong>
                  <small>
                    {formatDuration(item.duration)} · {item.formatLabel}
                    {library.watched.includes(item.id) ? " · Visto" : ""}
                  </small>
                </span>
              </button>
            ))}
          </div>
        </aside>
      </div>
    </div>
  );
}
