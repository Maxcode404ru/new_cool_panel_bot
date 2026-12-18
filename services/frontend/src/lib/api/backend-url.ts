export const BACKEND_API_PREFIX = "/api";

export function buildBackendUrl(baseUrl: string, path: string): string {
  return `${baseUrl}${BACKEND_API_PREFIX}${path}`;
}
