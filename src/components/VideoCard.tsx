import type { Video } from "../types";
import { formatDuration } from "../lib/format";
import { IconPlay } from "./Icons";
import { Thumb } from "./Thumb";

export function VideoCard({
  video,
  onOpen,
  watched = false,
  saved = false,
  compact = false,
}: {
  video: Video;
  onOpen: (video: Video) => void;
  watched?: boolean;
  saved?: boolean;
  compact?: boolean;
}) {
  return (
    <button
      type="button"
      className={compact ? "media-card compact" : "media-card"}
      onClick={() => onOpen(video)}
    >
      <div className="media-thumb">
        <Thumb src={video.thumbnail} />
        <span className="play-fab">
          <IconPlay />
        </span>
        {video.duration != null && <span className="duration-badge">{formatDuration(video.duration)}</span>}
        {watched && <span className="watched-badge">Visto</span>}
        {saved && !watched && <span className="saved-badge">Mi Lista</span>}
        {video.aiEnriched && <span className="ai-badge">IA</span>}
        {!video.aiEnriched && video.hasTranscript && <span className="cc-badge">CC</span>}
      </div>
      <div className="media-body">
        <h3>{video.title}</h3>
        <div className="pills">
          <span className="pill format">{video.formatLabel}</span>
          {video.topicLabels.slice(0, 1).map((label) => (
            <span key={label} className="pill">
              {label}
            </span>
          ))}
        </div>
      </div>
    </button>
  );
}

export function SeriesCard({
  title,
  cover,
  episodeCount,
  onOpen,
}: {
  title: string;
  cover: string;
  episodeCount: number;
  onOpen: () => void;
}) {
  return (
    <button type="button" className="series-poster" onClick={onOpen}>
      <div className="media-thumb">
        <Thumb src={cover} />
        <span className="play-fab">
          <IconPlay />
        </span>
        <span className="duration-badge">{episodeCount} ep.</span>
      </div>
      <div className="media-body">
        <h3>{title}</h3>
        <p>{episodeCount} episodios</p>
      </div>
    </button>
  );
}
