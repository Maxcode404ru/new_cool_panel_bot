"use client";

import { useState } from "react";
import { RotateCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { ProviderIcon } from "@/components/ui/provider-icon";
import type { Translations } from "@/lib/i18n";

interface TelegramLoginButtonProps {
  t: Translations["login"];
  checking?: boolean;
  next?: string;
}

export function TelegramLoginButton({ t, checking = false, next = "/dashboard" }: TelegramLoginButtonProps) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  const [trustDevice, setTrustDevice] = useState(false);

  async function startLogin() {
    if (checking) return;
    setError(false);
    setLoading(true);
    try {
      const params = new URLSearchParams({
        trust_device: String(trustDevice),
        terms_accepted: "true",
      });
      if (next && next !== "/dashboard") params.set("return_path", next);
      const res = await fetch(`/api/auth/telegram/login?${params.toString()}`);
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
        disabled={loading || checking}
        className="w-full"
      >
        {checking ? (
          <>
            <RotateCw size={18} className="motion-safe:animate-spin" />
            {t.checking_connection}
          </>
        ) : (
          <>
            <ProviderIcon provider="telegram" size={20} />
            {loading ? t.loading : t.telegram_button}
          </>
        )}
      </Button>
      {error && (
        <p className="mt-3 text-xs text-accent-bright text-center">{t.error_generic}</p>
      )}

      <label className="flex items-center justify-between gap-3 mt-4 cursor-pointer select-none">
        <span className="text-sm text-foreground">{t.trust_device_toggle_label}</span>
        <Switch
          checked={trustDevice}
          onCheckedChange={setTrustDevice}
          disabled={loading || checking}
          ariaLabel={t.trust_device_toggle_label}
        />
      </label>
    </div>
  );
}
