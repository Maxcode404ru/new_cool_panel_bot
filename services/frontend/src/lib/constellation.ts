const REFERENCE_WIDTH = 1440;
const REFERENCE_HEIGHT = 900;
const REFERENCE_NODE_COUNT = 56;
const MIN_NODE_COUNT = 18;
const MAX_NODE_COUNT = 96;
const NODE_DENSITY = REFERENCE_NODE_COUNT / (REFERENCE_WIDTH * REFERENCE_HEIGHT);

export const CONSTELLATION_FPS = 24;
export const CONSTELLATION_IDLE_FPS = 8;
export const CONSTELLATION_MAX_LINK_DISTANCE = 168;
export const CONSTELLATION_GROUP_LINK_DISTANCE = 96;

export function constellationNodeCount(width: number, height: number): number {
  const area = Math.max(1, width) * Math.max(1, height);
  return Math.min(
    MAX_NODE_COUNT,
    Math.max(MIN_NODE_COUNT, Math.round(area * NODE_DENSITY)),
  );
}

export function constellationGroupCount(nodeCount: number): number {
  return Math.min(12, Math.max(3, Math.round(nodeCount / 6)));
}

/**
 * Long links stay nearly invisible; only short cluster links approach the
 * configured low-contrast ceiling.
 */
export function constellationLinkOpacity(distance: number, sameGroup: boolean): number {
  const limit = sameGroup ? CONSTELLATION_GROUP_LINK_DISTANCE : CONSTELLATION_MAX_LINK_DISTANCE;
  if (distance >= limit) return 0;
  const falloff = 1 - distance / limit;
  return falloff * falloff * (sameGroup ? 0.19 : 0.11);
}
