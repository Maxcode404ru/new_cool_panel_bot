"use client";

import { useState } from "react";
import { ProviderSettingsCard } from "@/components/cabinet/admin/auth-providers/provider-settings-card";
import type { Translations } from "@/lib/i18n";
import type { AdminProviderOut } from "@/lib/api";
import { supportedAdminAuthProviders } from "@/lib/admin-auth-provider-settings";

interface AuthProvidersPanelProps {
  active: boolean;
  initialProviders: AdminProviderOut[] | null;
  t: Translations["admin_auth_providers"];
}

export function AuthProvidersPanel({ active, initialProviders, t }: AuthProvidersPanelProps) {
  const [providers, setProviders] = useState(initialProviders);

  if (!providers) {
    return <p className="text-sm text-muted-foreground">{t.fetch_error}</p>;
  }

  function handleUpdate(updated: AdminProviderOut) {
    setProviders((prev) => (prev ?? []).map((p) => (p.provider === updated.provider ? updated : p)));
  }

  const orderedProviders = supportedAdminAuthProviders(providers);

  return (
    <div>
      <h2 className="text-base font-semibold mb-1">{t.section_heading}</h2>
      <p className="text-xs text-muted-foreground mb-4 max-w-xl">{t.section_description}</p>
      <div className="space-y-4">
        {orderedProviders.map((provider) => (
          <ProviderSettingsCard key={provider.provider} active={active} provider={provider} t={t} onUpdate={handleUpdate} />
        ))}
      </div>
    </div>
  );
}
