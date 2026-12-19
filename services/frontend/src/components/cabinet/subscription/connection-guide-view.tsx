"use client";

import { useEffect, useMemo, useState } from "react";
import { Link2, Smartphone } from "lucide-react";
import { IconsaxCopy, IconsaxEye, IconsaxEyeSlash, IconsaxScanBarcode } from "@/components/ui/iconsax-link-icons";
import { QrModal } from "@/components/cabinet/qr-modal";
import { ModalPresence } from "@/components/ui/modal-motion";
import { SharedHighlight } from "@/components/ui/shared-highlight";
import { buttonVariants } from "@/components/ui/button-variants";
import type { ConnectionGuide } from "@/lib/api";
import {
  asRecord,
  asRecordList,
  detectConnectionPlatform,
  isNativeConnectionLink,
  localizedValue,
  safeConnectionLink,
  safeSvgDataUri,
} from "@/lib/connection-guide";
import { openTelegramMiniAppNativeConnection } from "@/lib/telegram-mini-app";
import { cn } from "@/lib/utils";
import type { Translations } from "@/lib/i18n";
import { useCopyFeedback } from "@/hooks/use-copy-feedback";
import { CopyOutline } from "@/components/ui/copy-outline";

interface ConnectionGuideViewProps {
  guide: ConnectionGuide;
  initialPlatformKey: string | null;
  devicesConnected: number | null;
  deviceLimit: number | null;
  t: Translations["subscription"];
}

// The inset shadow draws the 1px accent-mid/50 border of the selection pill.
const SELECTION_PILL_STYLE = { borderRadius: 8, boxShadow: "inset 0 0 0 1px rgb(103 0 0 / 0.5)" };
interface GuideIconProps {
  iconKey: unknown;
  library: Record<string, unknown>;
  className?: string;
  fallbackDot?: boolean;
}

function remnawaveIconKey(item: Record<string, unknown>): unknown {
  return item.svgIconKey ?? item.svgIcon ?? item.iconKey ?? item.icon;
}

function iconSource(iconKey: unknown, library: Record<string, unknown>): string | null {
  const directValue = typeof iconKey === "string" && iconKey.trim().startsWith("<svg") ? iconKey : null;
  const libraryValue = typeof iconKey === "string" ? library[iconKey] : null;
  const objectValue = asRecord(libraryValue);
  const rawValue = typeof libraryValue === "string" ? libraryValue : objectValue?.svg ?? objectValue?.content;
  return safeSvgDataUri(directValue ?? rawValue);
}

function GuideIcon({ iconKey, library, className = "h-5 w-5", fallbackDot = true }: GuideIconProps) {
  const src = iconSource(iconKey, library);
  if (!src) {
    if (!fallbackDot) return null;
    return (
      <span aria-hidden className={cn("inline-flex items-center justify-center text-accent-bright", className)}>
        •
      </span>
    );
  }

  // Remnawave SVGs are supplied as black/currentColor artwork. A CSS mask
  // preserves the sanitized shape while letting the dark cabinet recolor it.
  const maskImage = "url(\"" + src + "\")";
  return (
    <span
      aria-hidden
      className={cn("inline-block shrink-0", className)}
      style={{
        backgroundColor: "var(--color-accent-bright)",
        maskImage,
        WebkitMaskImage: maskImage,
        maskPosition: "center",
        WebkitMaskPosition: "center",
        maskRepeat: "no-repeat",
        WebkitMaskRepeat: "no-repeat",
        maskSize: "contain",
        WebkitMaskSize: "contain",
      }}
    />
  );
}

function GuideButton({
  button,
  locale,
  guide,
  library,
  t,
  clientName,
}: {
  button: Record<string, unknown>;
  locale: string;
  guide: ConnectionGuide;
  library: Record<string, unknown>;
  t: Translations["subscription"]["connection_guide"];
  clientName: string;
}) {
  const type = typeof button.type === "string" ? button.type : "";
  const href = safeConnectionLink(button.link, type, guide.subscription_url, guide.subscription_username);
  if (!href) return null;
  const resolvedHref = href;

  const label = localizedValue(button.text, locale) || t.open_button;
  const external = type.toLowerCase() === "external";
  function handleClick(event: React.MouseEvent<HTMLAnchorElement>) {
    if (isNativeConnectionLink(resolvedHref) && openTelegramMiniAppNativeConnection(resolvedHref, clientName)) {
      event.preventDefault();
    }
  }

  return (
    <a
      href={resolvedHref}
      target={external ? "_blank" : undefined}
      rel={external ? "noopener noreferrer" : undefined}
      onClick={handleClick}
      className={buttonVariants({ variant: "secondary", size: "sm", className: "max-w-full min-w-0" })}
    >
      <span className="min-w-0 truncate">{label}</span>
    </a>
  );
}

function GuideBlock({
  block,
  locale,
  guide,
  library,
  t,
  clientName,
}: {
  block: Record<string, unknown>;
  locale: string;
  guide: ConnectionGuide;
  library: Record<string, unknown>;
  t: Translations["subscription"]["connection_guide"];
  clientName: string;
}) {
  const title = localizedValue(block.title, locale);
  const description = localizedValue(block.description, locale);
  const buttons = asRecordList(block.buttons);
  return (
    <div className="min-w-0 rounded-lg border border-border bg-background/40 p-4">
      <div className="flex min-w-0 items-start gap-3">
        <GuideIcon
          iconKey={remnawaveIconKey(block)}
          library={library}
          className="h-5 w-5 shrink-0"
        />
        <div className="min-w-0 flex-1">
          {title && <h4 className="break-words text-sm font-semibold">{title}</h4>}
          {description && <p className="mt-1 break-words text-sm leading-relaxed text-muted-foreground">{description}</p>}
          {buttons.length > 0 && (
            <div className="mt-3 flex min-w-0 flex-wrap gap-2">
              {buttons.map((button, index) => (
                <GuideButton
                  key={String(button.text) + "-" + index}
                  button={button}
                  locale={locale}
                  guide={guide}
                  library={library}
                  t={t}
                  clientName={clientName}
                />
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function GuideApp({
  app,
  locale,
  guide,
  library,
  variant,
  t,
}: {
  app: Record<string, unknown>;
  locale: string;
  guide: ConnectionGuide;
  library: Record<string, unknown>;
  variant: "cards" | "accordion" | "minimal" | "timeline";
  t: Translations["subscription"]["connection_guide"];
}) {
  const name = localizedValue(app.name, locale) || t.app_fallback;
  const blocks = asRecordList(app.blocks);
  const appHeading = (
    <span className="flex min-w-0 items-center gap-2">
      <GuideIcon
        iconKey={remnawaveIconKey(app)}
        library={library}
        className="h-4 w-4 shrink-0"
      />
      <span className="min-w-0 break-words">{name}</span>
    </span>
  );
  const content = blocks.length > 0 ? (
    <div className={variant === "minimal" ? "space-y-2" : "space-y-3"}>
      {blocks.map((block, index) => (
        <GuideBlock
          key={name + "-" + index}
          block={block}
          locale={locale}
          guide={guide}
          library={library}
          t={t}
          clientName={name}
        />
      ))}
    </div>
  ) : (
    <p className="text-sm text-muted-foreground">{t.apps_empty}</p>
  );

  if (variant === "accordion") {
    return (
      <details className="group rounded-xl border border-border bg-muted/90 p-4" open>
        <summary className="flex cursor-pointer list-none items-center justify-between gap-3 text-sm font-semibold [&::-webkit-details-marker]:hidden">
          {appHeading}
          <span className="text-muted-foreground transition-transform motion-reduce:transition-none group-open:rotate-180">⌄</span>
        </summary>
        <div className="mt-4">{content}</div>
      </details>
    );
  }

  if (variant === "timeline") {
    return (
      <div className="relative min-w-0 border-l border-accent-mid/50 pl-5">
        <span className="absolute -left-1.5 top-1.5 h-3 w-3 rounded-full border border-accent-bright bg-background" />
        <h3 className="mb-3 text-sm font-semibold">{appHeading}</h3>
        {content}
      </div>
    );
  }

  return (
    <div
      className={
        variant === "minimal"
          ? "min-w-0 border-b border-border/70 pb-4 last:border-b-0 last:pb-0"
          : "min-w-0 rounded-xl border border-border bg-muted/90 p-5"
      }
    >
      <h3 className="mb-3 text-sm font-semibold">{appHeading}</h3>
      {content}
    </div>
  );
}

function splitSubscriptionLink(url: string): { prefix: string; key: string } {
  try {
    const origin = new URL(url).origin;
    return { prefix: origin + "/", key: url.slice(origin.length + 1) };
  } catch {
    return { prefix: "", key: url };
  }
}

function SubscriptionLinkCard({
  url,
  devicesConnected,
  deviceLimit,
  t,
}: {
  url: string | null;
  devicesConnected: number | null;
  deviceLimit: number | null;
  t: Translations["subscription"];
}) {
  const [revealed, setRevealed] = useState(false);
  const { copied, showCopied } = useCopyFeedback();
  const [qrOpen, setQrOpen] = useState(false);
  const parts = url ? splitSubscriptionLink(url) : null;

  async function copyUrl() {
    if (!url || !navigator.clipboard) return;
    try {
      await navigator.clipboard.writeText(url);
    } catch {
      // Clipboard permissions can be unavailable in an embedded WebView.
      return;
    }
    showCopied();
  }

  return (
    <section className="rounded-xl border border-border bg-muted/90 p-6">
      <div className="mb-4 flex items-center justify-between gap-3">
        <h2 className="text-base font-semibold">{t.connection_guide.subscription_heading}</h2>
        {devicesConnected !== null && deviceLimit !== null && (
          <span className="flex shrink-0 items-center gap-1.5 text-xs font-medium text-muted-foreground">
            <Smartphone size={14} />
            {t.devices_label} {devicesConnected} {t.devices_suffix} {deviceLimit}
          </span>
        )}
      </div>
      {parts ? (
        <>
          <div className="flex min-w-0 items-center gap-2">
            <code className="min-w-0 flex-1 truncate rounded-md border border-border bg-background/60 px-3 py-2 text-xs">
              <span>{parts.prefix}</span>
              <span className={cn("transition-[filter] motion-reduce:transition-none", !revealed && "select-none blur-[5px]")}>{parts.key}</span>
            </code>
            <button
              type="button"
              onClick={() => setRevealed((value) => !value)}
              aria-label={revealed ? t.connection_guide.hide_link : t.connection_guide.show_link}
              title={revealed ? t.connection_guide.hide_link : t.connection_guide.show_link}
              className={buttonVariants({ variant: "secondary", size: "xs", className: "h-9 w-9 shrink-0 p-0" })}
            >
              {revealed ? <IconsaxEyeSlash size={16} /> : <IconsaxEye size={16} />}
            </button>
          </div>
          <div className="mt-2 flex flex-col gap-2 sm:flex-row">
            <button
              type="button"
              onClick={copyUrl}
              aria-label={copied ? t.qr_copied_label : t.qr_copy_button}
              title={copied ? t.qr_copied_label : t.qr_copy_button}
              className={buttonVariants({
                variant: "secondary",
                size: "sm",
                className: copied
                  ? "copy-outline w-full border-transparent text-foreground sm:flex-1"
                  : "w-full sm:flex-1",
              })}
            >
              {copied && <CopyOutline />}
              <IconsaxCopy size={16} />
              {copied ? t.qr_copied_label : t.qr_copy_button}
            </button>
            <button
              type="button"
              onClick={() => setQrOpen(true)}
              aria-label={t.qr_open_button}
              title={t.qr_open_button}
              className={buttonVariants({ variant: "secondary", size: "sm", className: "w-full sm:flex-1" })}
            >
              <IconsaxScanBarcode size={16} />
              {t.qr_open_button}
            </button>
          </div>
        </>
      ) : (
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Link2 size={16} />
          <span>{t.connection_guide.subscription_link_unavailable}</span>
        </div>
      )}

      <ModalPresence>
        {qrOpen && url && (
          <QrModal
            url={url}
            heading={t.qr_modal_heading}
            alt={t.qr_alt}
            copyLabel={t.qr_copy_button}
            copiedLabel={t.qr_copied_label}
            closeLabel={t.qr_close_button}
            onClose={() => setQrOpen(false)}
          />
        )}
      </ModalPresence>
    </section>
  );
}

export function ConnectionGuideView({
  guide,
  initialPlatformKey,
  devicesConnected,
  deviceLimit,
  t,
}: ConnectionGuideViewProps) {
  const guideT = t.connection_guide;
  const config = asRecord(guide.config) ?? {};
  const uiConfig = asRecord(config.uiConfig) ?? {};
  const rawVariant = uiConfig.installationGuidesBlockType;
  const variant: "cards" | "accordion" | "minimal" | "timeline" =
    rawVariant === "accordion" || rawVariant === "minimal" || rawVariant === "timeline" ? rawVariant : "cards";
  const library = asRecord(config.svgLibrary) ?? {};
  const platforms = asRecord(config.platforms) ?? {};
  const platformEntries = useMemo(
    () =>
      Object.entries(platforms).map(([key, rawPlatform]) => {
        const data = asRecord(rawPlatform) ?? {};
        return {
          key,
          name: localizedValue(data.displayName, guide.locale) || key,
          iconKey: remnawaveIconKey(data),
          apps: asRecordList(data.apps),
        };
      }),
    [guide.locale, platforms],
  );
  const platformKeys = useMemo(() => platformEntries.map((platform) => platform.key), [platformEntries]);
  const platformSignature = platformKeys.join("|");
  const firstPlatformKey = platformKeys[0] ?? null;
  const initialSelection = initialPlatformKey && platformKeys.includes(initialPlatformKey) ? initialPlatformKey : firstPlatformKey;
  const [selectedPlatformKey, setSelectedPlatformKey] = useState<string | null>(initialSelection);
  const [selectedAppIndex, setSelectedAppIndex] = useState(0);

  useEffect(() => {
    if (platformKeys.length === 0) {
      setSelectedPlatformKey(null);
      return;
    }
    const detected = detectConnectionPlatform(platformKeys, navigator.userAgent);
    setSelectedPlatformKey((current) => (detected ?? (current && platformKeys.includes(current) ? current : platformKeys[0])));
  }, [platformSignature]);

  useEffect(() => {
    setSelectedAppIndex(0);
  }, [selectedPlatformKey]);

  const selectedPlatform = platformEntries.find((platform) => platform.key === selectedPlatformKey) ?? platformEntries[0] ?? null;
  const apps = selectedPlatform?.apps ?? [];
  const activeAppIndex = apps.length > 0 ? Math.min(selectedAppIndex, apps.length - 1) : 0;
  const activeApp = apps[activeAppIndex] ?? null;

  return (
    <div className="space-y-6">
      <SubscriptionLinkCard
        url={guide.subscription_url}
        devicesConnected={devicesConnected}
        deviceLimit={deviceLimit}
        t={t}
      />

      <section className="space-y-4">
        <h2 className="text-base font-semibold">{guideT.platforms_heading}</h2>
        {platformEntries.length === 0 ? (
          <div className="rounded-xl border border-border bg-muted/90 p-6">
            <p className="text-sm text-muted-foreground">{guideT.platforms_empty}</p>
          </div>
        ) : (
          <div className="min-w-0 rounded-xl border border-border bg-muted/90 p-6">
            <div className="min-w-0 pb-1">
              <div className="flex flex-wrap gap-2" role="tablist" aria-label={guideT.platforms_heading}>
                {platformEntries.map((platform) => {
                  const active = platform.key === selectedPlatform?.key;
                  return (
                    <div key={platform.key} className="relative shrink-0">
                      {active && (
                        <SharedHighlight
                          group="connection-platform-active"
                          className="pointer-events-none absolute -inset-0.5 bg-muted"
                          style={SELECTION_PILL_STYLE}
                        />
                      )}
                      <button
                        type="button"
                        role="tab"
                        aria-selected={active}
                        onClick={() => setSelectedPlatformKey(platform.key)}
                        className={buttonVariants({
                          variant: "ghost",
                          size: "xs",
                          className: cn("relative z-10 shrink-0 whitespace-nowrap", active && "text-foreground"),
                        })}
                      >
                        <GuideIcon iconKey={platform.iconKey} library={library} className="h-4 w-4 shrink-0" fallbackDot={false} />
                        <span>{platform.name}</span>
                      </button>
                    </div>
                  );
                })}
              </div>
            </div>

            {selectedPlatform && (
              <div className="mt-5 min-w-0 border-t border-border/60 pt-5">
                {apps.length === 0 ? (
                  <p className="text-sm text-muted-foreground">{guideT.apps_empty}</p>
                ) : (
                  <>
                    <div className="min-w-0 pb-1">
                      <div className="flex flex-wrap gap-2" role="tablist" aria-label={selectedPlatform.name}>
                        {apps.map((app, index) => {
                          const active = index === activeAppIndex;
                          const name = localizedValue(app.name, guide.locale) || guideT.app_fallback;
                          return (
                            <div key={selectedPlatform.key + "-" + index} className="relative shrink-0">
                              {active && (
                                <SharedHighlight
                                  group="connection-app-active"
                                  className="pointer-events-none absolute -inset-0.5 bg-muted"
                                  style={SELECTION_PILL_STYLE}
                                />
                              )}
                              <button
                                type="button"
                                role="tab"
                                aria-selected={active}
                                onClick={() => setSelectedAppIndex(index)}
                                className={buttonVariants({
                                  variant: "ghost",
                                  size: "xs",
                                  className: cn("relative z-10 max-w-[18rem] shrink-0 whitespace-nowrap", active && "text-foreground"),
                                })}
                              >
                                <GuideIcon iconKey={remnawaveIconKey(app)} library={library} className="h-4 w-4 shrink-0" fallbackDot={false} />
                                <span className="truncate">{name}</span>
                              </button>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                    {activeApp && (
                      <div className="mt-4">
                        <GuideApp
                          app={activeApp}
                          locale={guide.locale}
                          guide={guide}
                          library={library}
                          variant={variant}
                          t={guideT}
                        />
                      </div>
                    )}
                  </>
                )}
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
