import { useEffect, useState } from "react";

function upgradeThumb(src: string): string {
  return src.replace(/\/(hqdefault|mqdefault|sddefault|default)\.jpg$/i, "/hq720.jpg");
}

export function Thumb({ src, alt = "" }: { src: string; alt?: string }) {
  const upgraded = upgradeThumb(src);
  const [current, setCurrent] = useState(upgraded);

  useEffect(() => {
    setCurrent(upgraded);
  }, [upgraded]);

  return (
    <img
      src={current}
      alt={alt}
      loading="lazy"
      onError={() => {
        if (current !== src) setCurrent(src);
      }}
    />
  );
}
