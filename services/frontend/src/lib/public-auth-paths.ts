import { EXTERNAL_AUTH_PROVIDERS } from "./provider-constants.ts";

const externalProviders = EXTERNAL_AUTH_PROVIDERS.filter((provider) => provider !== "telegram");

/** Public browser init/callback routes for every external OAuth provider. */
export const EXTERNAL_AUTH_PUBLIC_PATHS = externalProviders.flatMap((provider) => [
  `/api/auth/${provider}/login`,
  `/api/auth/${provider}/callback`,
]);
