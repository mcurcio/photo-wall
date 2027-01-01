/** One picture of the Frame's screen: boxes in the screen's own pixels, as Central worked them out. */
export interface ScreenPicture {
  caption: string;
  /** The part of the screen to show: left, top, width, height. */
  view: readonly [number, number, number, number];
  boxes: readonly {
    /** `lit` and `card` are filled; `mark` is a dashed line that says where to look, never on the Frame. */
    kind: "lit" | "card" | "mark";
    at: readonly [number, number, number, number];
    fill?: string | null;
  }[];
}

export interface ScreenSketchProps {
  label: string;
  /** What the screen should look like first, then what it may look like instead. */
  pictures: readonly ScreenPicture[];
}

/**
 * ScreenSketch: what the Frame should look like now, beside what it looks like when something is off, so a
 * person knows what to look for before judging the Frame itself. Shades are exaggerated: a phone can't show
 * the real ones. Edges are drawn crisp, since a seam would read as a fault.
 */
export function ScreenSketch({ label, pictures }: ScreenSketchProps) {
  return (
    <div role="group" aria-label={label} className="grid min-w-0 grid-cols-2 gap-3 md:max-w-3xl md:grid-cols-3">
      {pictures.map((picture) => (
        <figure key={picture.caption} className="m-0 flex min-w-0 flex-col gap-1">
          <svg role="img" aria-label={picture.caption} viewBox={picture.view.join(" ")} shapeRendering="crispEdges"
            className="block w-full rounded-input border border-line-input">
            {picture.boxes.map(({ kind, at: [x, y, width, height], fill }, index) => kind === "mark" ? (
              <rect key={index} x={x} y={y} width={width} height={height} fill="none" strokeDasharray="6 4" strokeWidth={2}
                vectorEffect="non-scaling-stroke" className="stroke-notice" />
            ) : (
              // A card keeps an edge: one that matches the screen round it would not be seen.
              <rect key={index} x={x} y={y} width={width} height={height} fill={fill ?? undefined} vectorEffect="non-scaling-stroke"
                className={kind === "card" ? "stroke-muted" : undefined} />
            ))}
          </svg>
          <figcaption className="text-sm text-muted wrap-anywhere">{picture.caption}</figcaption>
        </figure>
      ))}
    </div>
  );
}
