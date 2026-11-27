"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { ProviderIcon } from "@/components/ui/provider-icon";
import type { Translations } from "@/lib/i18n";

interface TelegramLoginButtonProps {
  t: Translations["login"];
}

export function TelegramLoginButton({ t }: TelegramLoginButtonProps) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  const [trustDevice, setTrustDevice] = useState(false);

  async function startLogin() {
    setError(false);
    setLoading(true);
    try {
      const res = await fetch(`/api/auth/login?trust_device=${trustDevice}`);
      if (!res.ok) throw new Error("init failed");
      const data: { authorization_url: string } = await res.json();
      window.location.href = data.authorization_url;
    } catch {
      setLoading(false);
      setError(true);
    }
  }

  return (
    <div className="w-full">
      <Button
        type="button"
        variant="primary"
        size="lg"
        onClick={startLogin}
        disabled={loading}
        className="w-full"
      >
        <ProviderIcon provider="telegram" size={20} />
        {loading ? t.loading : t.telegram_button}
      </Button>
      {error && (
        <p className="mt-3 text-xs text-accent-bright text-center">{t.error_generic}</p>
      )}

      <label className="flex items-center justify-between gap-3 mt-4 cursor-pointer select-none">
        <span className="text-sm text-foreground">{t.trust_device_toggle_label}</span>
        <Switch
          checked={trustDevice}
          onCheckedChange={setTrustDevice}
          disabled={loading}
          ariaLabel={t.trust_device_toggle_label}
        />
      </label>
    </div>
  );
}
