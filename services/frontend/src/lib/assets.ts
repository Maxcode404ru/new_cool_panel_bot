import manifest from "../../scripts/assets.manifest.json";

// Static assets live under `public/` and are served same-origin. Paths in the
// manifest are relative to the public root. Bump `assetVersion` whenever an
// existing file changes so browsers and edge caches receive a new URL.

type AssetKey = keyof typeof manifest.assets;

const ASSET_VERSION = encodeURIComponent(manifest.assetVersion);

export const ASSETS: Record<AssetKey, string> = Object.fromEntries(
  Object.entries(manifest.assets).map(([key, path]) => [key, `/${path}?v=${ASSET_VERSION}`]),
) as Record<AssetKey, string>;
