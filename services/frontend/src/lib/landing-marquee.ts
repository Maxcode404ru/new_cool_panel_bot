/** A location strip scrolls only when one full list is wider than its container. */
export function marqueeNeedsScroll(contentWidth: number, containerWidth: number): boolean {
  if (
    !Number.isFinite(contentWidth)
    || !Number.isFinite(containerWidth)
    || containerWidth <= 0
  ) {
    return false;
  }
  return contentWidth > containerWidth + 0.5;
}
