import * as React from "react";

export interface SectionProps {
  /** The section's heading and its region's accessible name. */
  title: string;
  /** A new value (the section's next read) tries a failed section again. */
  resetKey?: unknown;
  /** `label` (default): a quiet small-caps label over a section of a page. `name`: the title is
   * a thing's own name (a connection, a card), in sentence case as typed. */
  heading?: "label" | "name";
  children: React.ReactNode;
}

type HeadingTag = "h2" | "h3" | "h4" | "h5" | "h6";

/**
 * The level of the next heading drawn, set by `HeadingLevel`: an object page whose own name is its
 * h1 says 2. A Section's title takes it and the headings inside the Section take the next, so levels
 * never skip (WCAG 1.3.1; axe `heading-order`). Unset, each heading keeps its own level (a Section's
 * title h3, under a shell's h1 and a page's h2).
 */
const Level = React.createContext<number | null>(null);

/** Sets the level of the next heading drawn for everything inside it (see `Level`). */
export function HeadingLevel({ level, children }: { level: number; children: React.ReactNode }) {
  return <Level.Provider value={level}>{children}</Level.Provider>;
}

/** A heading's tag at the current level (`HeadingLevel`), or at `unset` where none is set. */
export function useHeadingTag(unset: number): HeadingTag {
  return `h${Math.min(Math.max(React.useContext(Level) ?? unset, 2), 6)}` as HeadingTag;
}

interface BoundaryProps {
  resetKey?: unknown;
  children: React.ReactNode;
}

class Boundary extends React.Component<BoundaryProps, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidUpdate(previous: BoundaryProps) {
    if (this.state.failed && previous.resetKey !== this.props.resetKey) {
      this.setState({ failed: false });
    }
  }

  render() {
    if (this.state.failed) {
      return (
        <p role="alert" className="m-0 font-semibold text-alarm">
          This section could not be shown. The rest of the page is current.
        </p>
      );
    }
    return this.props.children;
  }
}

/**
 * Section: a titled card and region with its own error boundary, so a section whose
 * render throws (a served payload that drifted) says so while the rest of the page stays.
 */
export function Section({ title, resetKey, heading = "label", children }: SectionProps) {
  const level = React.useContext(Level) ?? 3;
  const Heading = useHeadingTag(3);
  return (
    <section
      aria-label={title}
      className="min-w-0 rounded-card border border-line bg-surface-raised px-4 py-3"
    >
      <Heading className={heading === "name"
        ? "m-0 mb-2 text-base font-medium wrap-anywhere text-text"
        : "m-0 mb-2 text-sm font-normal tracking-wide text-muted uppercase"}>
        {title}
      </Heading>
      <HeadingLevel level={level + 1}>
        <Boundary resetKey={resetKey}>{children}</Boundary>
      </HeadingLevel>
    </section>
  );
}
