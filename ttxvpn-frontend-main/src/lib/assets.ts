import manifest from "../../scripts/assets.manifest.json";

// CDN assets are loaded directly by the browser; no local copy or runtime
// synchronization is used.

type AssetKey = keyof typeof manifest.assets;

export const ASSETS: Record<AssetKey, string> = Object.fromEntries(
  Object.entries(manifest.assets).map(([key, path]) => [key, `${manifest.cdnBase}/${path}`]),
) as Record<AssetKey, string>;
