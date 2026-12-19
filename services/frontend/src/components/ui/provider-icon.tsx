import { ASSETS } from "@/lib/assets";
import { cn } from "@/lib/utils";
import type { ExternalAuthProvider } from "@/lib/api";

const PROVIDER_ICON_ASSET = {
  telegram: ASSETS.providerTelegram,
  google: ASSETS.providerGoogle,
  yandex: ASSETS.providerYandex,
  discord: ASSETS.providerDiscord,
  github: ASSETS.providerGithub,
} as const;

interface ProviderIconProps {
  provider: ExternalAuthProvider | string;
  size?: number;
  className?: string;
}

export function ProviderIcon({ provider, size = 20, className }: ProviderIconProps) {
  const src = PROVIDER_ICON_ASSET[provider as keyof typeof PROVIDER_ICON_ASSET];
  if (!src) return null;
  return (
    <img
      src={src}
      alt=""
      width={size}
      height={size}
      className={cn(provider === "github" && "theme-adaptive-icon", className)}
    />
  );
}
