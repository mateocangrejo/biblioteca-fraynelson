import type { Catalog, Filters, LibraryState, Video } from "../types";
import { EMPTY_FILTERS } from "../lib/search";
import { VideoCard } from "../components/VideoCard";

export function ExploreView({
  catalog,
  filters,
  videos,
  total,
  page,
  pageSize,
  paginated,
  semantic,
  loading,
  library,
  onFilters,
  onPage,
  onOpenVideo,
}: {
  catalog: Catalog;
  filters: Filters;
  videos: Video[];
  total: number;
  page: number;
  pageSize: number;
  paginated: boolean;
  semantic: boolean;
  loading: boolean;
  library: LibraryState;
  onFilters: (filters: Filters) => void;
  onPage: (page: number) => void;
  onOpenVideo: (video: Video) => void;
}) {
  const pageCount = Math.max(1, Math.ceil(total / pageSize));

  return (
    <section className="page-section">
      <div className="page-head">
        <div>
          <p className="eyebrow">Catálogo</p>
          <h1>Explorar</h1>
          <p>
            {loading ? "Buscando en el catálogo…" : `${total} videos coinciden con tu búsqueda.`}
            {semantic && !loading ? <span className="semantic-pill">Búsqueda semántica</span> : null}
          </p>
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
        {(catalog.stats.aiEnriched || catalog.stats.withTranscript) ? (
          <select value={filters.enriched} onChange={(e) => onFilters({ ...filters, enriched: e.target.value })}>
            <option value="">Toda ficha</option>
            {catalog.stats.aiEnriched ? <option value="ai">Con ficha IA</option> : null}
            {catalog.stats.withTranscript ? <option value="transcript">Con transcripción</option> : null}
          </select>
        ) : null}
        <select value={filters.sort} onChange={(e) => onFilters({ ...filters, sort: e.target.value as Filters["sort"] })}>
          <option value="newest">Más recientes</option>
          <option value="longest">Más largos</option>
          <option value="views">Más vistos</option>
        </select>
        <button type="button" className="btn ghost" onClick={() => onFilters({ ...EMPTY_FILTERS, query: filters.query })}>
          Limpiar filtros
        </button>
      </div>

      {videos.length === 0 && !loading ? (
        <p className="empty">No hay videos con esos filtros. Prueba otra palabra o limpia la búsqueda.</p>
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

      {paginated && total > pageSize && (
        <div className="pager">
          <button type="button" className="btn ghost" disabled={page <= 0} onClick={() => onPage(page - 1)}>
            Anterior
          </button>
          <span>
            Página {page + 1} de {pageCount}
          </span>
          <button
            type="button"
            className="btn ghost"
            disabled={page + 1 >= pageCount}
            onClick={() => onPage(page + 1)}
          >
            Siguiente
          </button>
        </div>
      )}
    </section>
  );
}
