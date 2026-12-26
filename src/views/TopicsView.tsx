import type { Catalog } from "../types";
import { TOPIC_TILE_COLORS } from "../lib/browse";

export function TopicsView({ catalog, onOpenTopic }: { catalog: Catalog; onOpenTopic: (id: string) => void }) {
  return (
    <section className="page-section">
      <div className="page-head">
        <div>
          <p className="eyebrow">Explorar por eje</p>
          <h1>Temas</h1>
          <p>Entra por el eje que quieres estudiar o rezar hoy.</p>
        </div>
      </div>
      <div className="topic-tiles">
        {catalog.topics.map((topic) => (
          <button
            key={topic.id}
            type="button"
            className="topic-tile"
            style={{ background: TOPIC_TILE_COLORS[topic.id] ?? "#3a342c" }}
            onClick={() => onOpenTopic(topic.id)}
          >
            <strong>{topic.label}</strong>
            <p>{topic.blurb}</p>
            <span>{topic.count} videos</span>
          </button>
        ))}
      </div>
    </section>
  );
}
