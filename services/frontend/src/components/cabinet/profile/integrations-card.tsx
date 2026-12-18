"use client";

import { useState } from "react";
import { Check } from "lucide-react";
import { ProviderIcon } from "@/components/ui/provider-icon";
import { Badge } from "@/components/ui/badge";
import type { Translations } from "@/lib/i18n";
import type { IntegrationStatus, ProviderStatus } from "@/lib/api";
import { EXTERNAL_AUTH_PROVIDERS } from "@/lib/provider-constants";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";

interface IntegrationsCardProps {
  initialIntegrations: IntegrationStatus[] | null;
  providers: ProviderStatus[];
  t: Translations["profile"];
  onError: (message: string) => void;
}

const PROVIDER_LABEL_KEYS = {
  telegram: "provider_telegram",
  google: "provider_google",
  yandex: "provider_yandex",
  discord: "provider_discord",
  github: "provider_github",
} as const;

export function IntegrationsCard({ initialIntegrations, providers, t, onError }: IntegrationsCardProps) {
  const [connecting, setConnecting] = useState<string | null>(null);

  if (!initialIntegrations) {
    return (
      <div className="bg-muted/90 border border-border border-dashed rounded-xl p-6">
        <p className="text-sm text-muted-foreground">{t.integrations_unavailable}</p>
      </div>
    );
  }

  const availability = new Map(providers.map((p) => [p.provider, p.available]));
  const byProvider = new Map(initialIntegrations.map((i) => [i.provider, i]));

  async function connect(provider: string) {
    setConnecting(provider);
    try {
      const initUrl =
        provider === "telegram" ? "/api/auth/telegram/login?mode=link" : `/api/auth/${provider}/login?mode=link`;
      const res = await fetch(initUrl);
      if (!res.ok) throw new Error("init failed");
      const data: { authorization_url: string } = await res.json();
      window.location.href = data.authorization_url;
    } catch {
      setConnecting(null);
      onError(t.link_generic_error);
    }
  }

  return (
    <Card>
      <h2 className="text-base font-semibold mb-1">{t.integrations_heading}</h2>
      <p className="text-xs text-muted-foreground mb-4">{t.integrations_description}</p>

      <div className="space-y-2">
        {EXTERNAL_AUTH_PROVIDERS.filter((provider) => availability.get(provider) ?? false).map((provider) => {
          const status = byProvider.get(provider);
          const connected = status?.connected ?? false;

          return (
            <div
              key={provider}
              className="flex items-center justify-between gap-3 rounded-lg border border-border bg-background/40 px-4 py-3"
            >
              <div className="flex items-center gap-3 min-w-0">
                <ProviderIcon provider={provider} size={22} />
                <div className="min-w-0">
                  <div className="text-sm font-medium">{t[PROVIDER_LABEL_KEYS[provider]]}</div>
                  {connected && status?.display_name && (
                    <div className="text-xs text-muted-foreground truncate">{status.display_name}</div>
                  )}
                </div>
              </div>

              <div className="flex shrink-0 items-center justify-end">
                {connected ? (
                  <Badge className="min-h-9 whitespace-nowrap border-green-500/30 bg-green-500/10 px-4 py-2 text-sm text-green-500">
                    <Check size={14} />
                    {t.status_connected}
                  </Badge>
                ) : (
                  <button
                    type="button"
                    onClick={() => connect(provider)}
                    disabled={connecting !== null}
                    className={buttonVariants({ variant: "secondary", size: "sm", className: "shrink-0 whitespace-nowrap" })}
                  >
                    {connecting === provider ? t.connecting : t.connect_button}
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </Card>
  );
}
