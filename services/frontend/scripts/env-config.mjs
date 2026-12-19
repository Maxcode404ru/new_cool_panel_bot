const PLACEHOLDER_PATTERN = /^<[A-Z0-9_]+>$/;

export const JWT_SECRET_MIN_LENGTH = 32;
export const DEFAULT_BACKEND_URL = "http://backend:8080";
export const CONFIGURATION_VARIABLES = [
  "FRONTEND_PORT", "NEXT_TELEMETRY_DISABLED", "NEXT_PUBLIC_SITE_URL",
  "DISABLE_CSP", "NEXT_PUBLIC_BOT_USERNAME", "BACKEND_INTERNAL_URL",
  "INTERNAL_API_KEY", "JWT_SECRET", "SUPPORT_MULTI_IMAGE_ENABLED",
];
const BUILD_VARIABLES = [
  "NEXT_PUBLIC_SITE_URL", "NEXT_PUBLIC_BOT_USERNAME", "DISABLE_CSP", "NEXT_TELEMETRY_DISABLED",
];

/** @param {string | undefined} value */
export function isPlaceholder(value) {
  return value !== undefined && PLACEHOLDER_PATTERN.test(value.trim());
}

/** @param {string} value */
function isHttpUrl(value) {
  try {
    const url = new URL(value);
    return (url.protocol === "http:" || url.protocol === "https:") && (!url.port || Number(url.port) >= 1);
  } catch {
    return false;
  }
}

/** @param {string} value */
function isPublicSiteUrl(value) {
  if (!isHttpUrl(value)) return false;
  const url = new URL(value);
  return !url.username && !url.password;
}

/** @param {string} value */
function isBackendUrl(value) {
  if (!isHttpUrl(value)) return false;
  const url = new URL(value);
  return !url.username && !url.password && !url.search && !url.hash &&
    value === value.trim() && !/[?#]/.test(value);
}

/**
 * @param {Readonly<Record<string, string | undefined>>} env
 * @param {"build" | "runtime"} stage
 */
export function configurationProblems(env, stage = "runtime") {
  const problems = [];
  const names = stage === "build" ? BUILD_VARIABLES : [...CONFIGURATION_VARIABLES, "PORT"];
  for (const name of names) {
    if (isPlaceholder(env[name])) {
      problems.push(`${name} is a placeholder; set a real value or leave it empty if optional`);
    }
  }
  const siteUrl = env.NEXT_PUBLIC_SITE_URL ?? "";
  if (!isPlaceholder(siteUrl) && !isPublicSiteUrl(siteUrl)) {
    problems.push("NEXT_PUBLIC_SITE_URL must be an absolute HTTP(S) URL without credentials");
  }
  for (const name of ["DISABLE_CSP", ...(stage === "runtime" ? ["SUPPORT_MULTI_IMAGE_ENABLED"] : [])]) {
    const value = env[name];
    if (value && !isPlaceholder(value) && value !== "true" && value !== "false") {
      problems.push(`${name} must be true or false (or empty for false)`);
    }
  }
  const telemetry = env.NEXT_TELEMETRY_DISABLED;
  if (telemetry && !isPlaceholder(telemetry) && telemetry !== "0" && telemetry !== "1") {
    problems.push("NEXT_TELEMETRY_DISABLED must be 0 or 1 (or empty for enabled telemetry)");
  }
  if (stage === "build") return problems;

  const jwtSecret = env.JWT_SECRET ?? "";
  if (!isPlaceholder(jwtSecret) && (!jwtSecret.trim() || jwtSecret.length < JWT_SECRET_MIN_LENGTH)) {
    problems.push(`JWT_SECRET must be at least ${JWT_SECRET_MIN_LENGTH} characters and not blank`);
  }
  const backendUrl = env.BACKEND_INTERNAL_URL ?? DEFAULT_BACKEND_URL;
  if (!isPlaceholder(backendUrl) && !isBackendUrl(backendUrl)) {
    problems.push("BACKEND_INTERNAL_URL must be an absolute HTTP(S) base URL without credentials, query or fragment");
  }
  for (const name of ["FRONTEND_PORT", "PORT"]) {
    const value = env[name];
    if (value && !isPlaceholder(value) && (!/^\d+$/.test(value) || Number(value) < 1 || Number(value) > 65535)) {
      problems.push(`${name} must be an integer from 1 to 65535 (or empty for the default)`);
    }
  }
  return problems;
}
