"use client";

import { useState } from "react";
import { ProviderIcon } from "@/components/ui/provider-icon";
import { buttonVariants } from "@/components/ui/button-variants";
import type { Translations } from "@/lib/i18n";
import type { ProviderStatus } from "@/lib/api";

interface ExternalLoginButtonsProps {
  providers: ProviderStatus[];
  t: Translations["login"];
  next?: string;
}

const LABEL_KEYS = {
  google: "external_google",
  yandex: "external_yandex",
  discord: "external_discord",
  github: "external_github",
} as const;

export function ExternalLoginButtons({ providers, t, next = "/dashboard" }: ExternalLoginButtonsProps) {
  const [loadingProvider, setLoadingProvider] = useState<string | null>(null);
  const [error, setError] = useState(false);

  const available = providers.filter(
    (p): p is ProviderStatus & { provider: keyof typeof LABEL_KEYS } =>
      p.provider !== "telegram" && p.available && Object.hasOwn(LABEL_KEYS, p.provider)
  );

  if (available.length === 0) return null;

  async function startLogin(provider: string) {
    setError(false);
    setLoadingProvider(provider);
    try {
      const params = new URLSearchParams({ mode: "login", terms_accepted: "true" });
      if (next && next !== "/dashboard") params.set("return_path", next);
      const res = await fetch(`/api/auth/${provider}/login?${params.toString()}`);
      if (!res.ok) throw new Error("init failed");
      const data: { authorization_url: string } = await res.json();
      window.location.href = data.authorization_url;
    } catch {
      setLoadingProvider(null);
      setError(true);
    }
  }

  return (
    <div className="mt-5">
      <div role="separator" aria-label={t.external_divider_label} className="mb-4 flex items-center gap-3">
        <span aria-hidden="true" className="h-px flex-1 bg-border" />
        <span className="shrink-0 text-xs text-muted-foreground">{t.external_divider_label}</span>
        <span aria-hidden="true" className="h-px flex-1 bg-border" />
      </div>

      <div className="space-y-2">
        {available.map(({ provider }) => (
          <button
            key={provider}
            type="button"
            onClick={() => startLogin(provider)}
            disabled={loadingProvider !== null}
            className={buttonVariants({ variant: "secondary", size: "md", className: "w-full gap-2.5" })}
          >
            <ProviderIcon provider={provider} size={20} />
            {loadingProvider === provider ? t.loading : t[LABEL_KEYS[provider]]}
          </button>
        ))}
        {error && <p className="mt-2 text-xs text-accent-bright text-center">{t.error_generic}</p>}
      </div>
    </div>
  );
}
