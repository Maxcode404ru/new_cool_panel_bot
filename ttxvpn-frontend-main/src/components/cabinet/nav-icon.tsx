import type { ReactNode } from "react";

interface NavIconProps {
  /** Rest size in px; the outer cell keeps it, so the row geometry never changes. */
  size: number;
  /** Active size in px; keep `activeSize - size` even so the icon stays on whole pixels. */
  activeSize: number;
  active: boolean;
  /** An `<img>` or SVG icon with `className="size-full"`. */
  children: ReactNode;
}

// Active navigation icons grow by animating their real size instead of a
// transform scale: the browser repaints the source image or vector on every
// frame, so the icon stays sharp while it grows and at rest.
export function NavIcon({ size, activeSize, active, children }: NavIconProps) {
  const current = active ? activeSize : size;

  return (
    <span aria-hidden="true" className="inline-flex shrink-0 items-center justify-center" style={{ width: size, height: size }}>
      <span
        className="flex shrink-0 transition-[width,height] duration-300 ease-out motion-reduce:transition-none"
        style={{ width: current, height: current }}
      >
        {children}
      </span>
    </span>
  );
}
