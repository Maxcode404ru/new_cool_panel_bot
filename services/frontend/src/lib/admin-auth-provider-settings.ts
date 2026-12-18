export const MANAGEABLE_AUTH_PROVIDERS = ["telegram", "google", "yandex", "discord", "github"] as const;
export type ManageableAuthProvider = (typeof MANAGEABLE_AUTH_PROVIDERS)[number];

export const ADMIN_AUTH_PROVIDER_LABEL_KEYS = {
  telegram: "provider_telegram",
  google: "provider_google",
  yandex: "provider_yandex",
  discord: "provider_discord",
  github: "provider_github",
} as const;

export type AuthProviderSource = "database" | "unconfigured";
export type AdminProviderStatus = "active" | "inactive" | "error";
export type AdminProviderStatusError =
  | "provider_unavailable"
  | "provider_credentials_invalid"
  | "encryption_key_missing"
  | "encryption_key_invalid";

export interface AdminProviderOut {
  provider: string;
  source: AuthProviderSource;
  enabled: boolean;
  client_id: string | null;
  client_secret_configured: boolean;
  sole_login_users_count: number;
  status?: AdminProviderStatus;
  status_error?: AdminProviderStatusError | null;
}

/** Keep the backend response order only for unknown providers; Telegram is always first. */
export function orderAdminAuthProviders(providers: readonly AdminProviderOut[]): AdminProviderOut[] {
  const order = new Map<string, number>(
    MANAGEABLE_AUTH_PROVIDERS.map((provider, index) => [provider, index]),
  );
  return providers
    .map((provider, index) => ({ provider, index }))
    .sort((left, right) => {
      const leftOrder = order.get(left.provider.provider) ?? MANAGEABLE_AUTH_PROVIDERS.length;
      const rightOrder = order.get(right.provider.provider) ?? MANAGEABLE_AUTH_PROVIDERS.length;
      return leftOrder === rightOrder ? left.index - right.index : leftOrder - rightOrder;
    })
    .map(({ provider }) => provider);
}

export function supportedAdminAuthProviders(providers: readonly AdminProviderOut[]): AdminProviderOut[] {
  return orderAdminAuthProviders(providers).filter((provider) =>
    Object.hasOwn(ADMIN_AUTH_PROVIDER_LABEL_KEYS, provider.provider),
  );
}
