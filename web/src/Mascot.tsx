export type MascotState = "idle" | "working" | "done" | "error";

/**
 * Pixel-art panda with a pen. The only mascot in the product; drawn with crisp
 * SVG rects so it stays sharp at every size. Motion lives in index.css and is
 * disabled under prefers-reduced-motion.
 */
export function Mascot({
  state = "idle",
  size = 44,
  label = "Bloggy panda",
}: {
  state?: MascotState;
  size?: number;
  label?: string;
}) {
  const height = Math.round((size * 16) / 17);
  return (
    <span
      className={`panda panda-${state}`}
      role="img"
      aria-label={label}
      style={{ width: size, height }}
    >
      <svg
        xmlns="http://www.w3.org/2000/svg"
        viewBox="0 0 17 16"
        width={size}
        height={height}
        shapeRendering="crispEdges"
        aria-hidden="true"
      >
        {/* White fur (head and belly) */}
        <rect x="2" y="3" width="10" height="6" fill="#ffffff" />
        <rect x="1" y="4" width="12" height="4" fill="#ffffff" />
        <rect x="4" y="11" width="6" height="1" fill="#ffffff" />
        <rect x="3" y="12" width="8" height="2" fill="#ffffff" />

        {/* Pink cheeks */}
        <rect x="1" y="7" width="1" height="1" fill="#ff9ebb" />
        <rect x="12" y="7" width="1" height="1" fill="#ff9ebb" />

        {/* Black fur (ears, outline, patches, nose, body, paws, feet) */}
        <g fill="#1e1e24">
          <rect x="1" y="0" width="3" height="1" />
          <rect x="10" y="0" width="3" height="1" />
          <rect x="0" y="1" width="5" height="1" />
          <rect x="9" y="1" width="5" height="1" />
          <rect x="0" y="2" width="14" height="1" />
          <rect x="1" y="3" width="1" height="1" />
          <rect x="12" y="3" width="1" height="1" />
          <rect x="0" y="4" width="1" height="4" />
          <rect x="13" y="4" width="1" height="4" />
          <rect x="2" y="5" width="3" height="3" />
          <rect x="9" y="5" width="3" height="3" />
          <rect x="6" y="7" width="2" height="1" />
          <rect x="1" y="8" width="1" height="1" />
          <rect x="12" y="8" width="1" height="1" />
          <rect x="14" y="8" width="3" height="1" />
          <rect x="2" y="9" width="15" height="1" />
          <rect x="1" y="10" width="13" height="1" />
          <rect x="0" y="11" width="4" height="1" />
          <rect x="10" y="11" width="3" height="1" />
          <rect x="0" y="12" width="3" height="1" />
          <rect x="11" y="12" width="1" height="1" />
          <rect x="2" y="13" width="1" height="1" />
          <rect x="11" y="13" width="1" height="1" />
          <rect x="2" y="14" width="10" height="1" />
          <rect x="3" y="15" width="2" height="1" />
          <rect x="9" y="15" width="2" height="1" />
        </g>

        {/* Blinking eyes */}
        <rect className="panda-eye" x="3" y="6" width="1" height="1" fill="#ffffff" />
        <rect className="panda-eye" x="10" y="6" width="1" height="1" fill="#ffffff" />

        {/* Pen */}
        <g className="panda-pen">
          <rect x="15" y="0" width="1" height="1" fill="#334155" />
          <rect x="15" y="1" width="1" height="7" fill="#3b82f6" />
          <rect x="16" y="2" width="1" height="2" fill="#cbd5e1" />
          <rect x="15" y="10" width="1" height="1" fill="#cbd5e1" />
          <rect x="15" y="11" width="1" height="1" fill="#1e293b" />
        </g>
      </svg>
    </span>
  );
}
