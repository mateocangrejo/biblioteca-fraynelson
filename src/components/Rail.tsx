import { useRef, type ReactNode } from "react";
import { IconChevron } from "./Icons";

export function Rail({
  title,
  onSeeAll,
  children,
}: {
  title: string;
  onSeeAll?: () => void;
  children: ReactNode;
}) {
  const scroller = useRef<HTMLDivElement>(null);

  function scrollBy(direction: number) {
    const node = scroller.current;
    if (!node) return;
    node.scrollBy({ left: direction * Math.max(node.clientWidth * 0.82, 280), behavior: "smooth" });
  }

  return (
    <section className="rail">
      <div className="rail-head">
        <h2>{title}</h2>
        <div className="rail-actions">
          {onSeeAll && (
            <button type="button" className="text-link" onClick={onSeeAll}>
              Ver todo
            </button>
          )}
          <button type="button" className="rail-chevron" onClick={() => scrollBy(-1)} aria-label="Anterior">
            <IconChevron dir="left" />
          </button>
          <button type="button" className="rail-chevron" onClick={() => scrollBy(1)} aria-label="Siguiente">
            <IconChevron dir="right" />
          </button>
        </div>
      </div>
      <div className="rail-track" ref={scroller}>
        {children}
      </div>
    </section>
  );
}
