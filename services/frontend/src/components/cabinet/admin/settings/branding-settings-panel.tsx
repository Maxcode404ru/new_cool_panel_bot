"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { Palette } from "lucide-react";
import { BrandMark } from "@/components/branding/brand-mark";
import { BrandingAppearanceFields } from "@/components/cabinet/admin/settings/branding-appearance-fields";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  DEFAULT_BRANDING_APPEARANCE,
  DEFAULT_BRANDING_NAME,
  parseBrandingAdminSnapshot,
  type BrandingAppearance,
} from "@/lib/branding-appearance";
import type { AdminBrandingSettings, AdminBrandingSettingsUpdate } from "@/lib/api";
import type { Translations } from "@/lib/i18n";

interface BrandingSettingsPanelProps {
  initialSettings: AdminBrandingSettings | null;
  t: Translations["admin_settings"];
}

const MAX_LOGO_BYTES = 5 * 1024 * 1024;
const MAX_FONT_BYTES = 2 * 1024 * 1024;
const ALLOWED_LOGO_TYPES = new Set(["image/png", "image/jpeg", "image/webp"]);

function inputClass(): string {
  return "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";
}

function errorMessage(detail: string | null, t: Translations["admin_settings"]["branding"]): string | null {
  if (!detail) return null;
  const messages: Record<string, string> = {
    invalid_brand_name: t.invalid_name,
    invalid_logo_url: t.invalid_logo_url,
    unsupported_logo_image: t.unsupported_logo_image,
    logo_file_too_large: t.logo_file_too_large,
    logo_source_unavailable: t.logo_source_unavailable,
    invalid_brand_theme: t.appearance_unsupported,
    invalid_brand_background: t.appearance_unsupported,
    invalid_brand_accent: t.invalid_accent,
    custom_font_missing: t.custom_font_missing,
    font_file_too_large: t.font_file_too_large,
    unsupported_font_format: t.unsupported_font_format,
  };
  return messages[detail] ?? null;
}

function validLogoUrl(value: string): boolean {
  try {
    const url = new URL(value);
    return url.protocol === "https:" && !url.username && !url.password && value.length <= 2048;
  } catch {
    return false;
  }
}

function appearanceFromSettings(settings: AdminBrandingSettings | null): BrandingAppearance {
  if (!settings) return DEFAULT_BRANDING_APPEARANCE;
  return {
    theme: settings.theme,
    background: settings.background,
    accent: settings.accent,
    accentMid: settings.accentMid,
    accentBright: settings.accentBright,
    font: settings.font,
    customFontRevision: settings.customFontRevision,
    customFontName: settings.customFontName,
  };
}

function payloadAppearance(appearance: BrandingAppearance): AdminBrandingSettingsUpdate {
  return {
    theme: appearance.theme,
    background: appearance.background,
    accent_color: appearance.accent.trim().toLowerCase(),
    accent_mid_color: appearance.accentMid.trim().toLowerCase(),
    accent_bright_color: appearance.accentBright.trim().toLowerCase(),
    font: appearance.font,
  };
}

export function BrandingSettingsPanel({ initialSettings, t }: BrandingSettingsPanelProps) {
  const router = useRouter();
  const [settings, setSettings] = useState(initialSettings);
  const [name, setName] = useState(initialSettings?.name ?? DEFAULT_BRANDING_NAME);
  const [appearance, setAppearance] = useState<BrandingAppearance>(appearanceFromSettings(initialSettings));
  const [logoSourceUrl, setLogoSourceUrl] = useState(initialSettings?.logo_source_url ?? "");
  const [logoUrlChanged, setLogoUrlChanged] = useState(false);
  const [clearLogo, setClearLogo] = useState(false);
  const [logoFile, setLogoFile] = useState<File | null>(null);
  const [logoFilePreview, setLogoFilePreview] = useState<string | null>(null);
  const [fontFile, setFontFile] = useState<File | null>(null);
  const [pending, setPending] = useState(false);
  const [fontUploading, setFontUploading] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(initialSettings ? null : t.branding.fetch_error);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const panelT = t.branding;
  const appearanceSupported = settings?.appearance_supported ?? false;

  useEffect(() => {
    setSettings(initialSettings);
    setName(initialSettings?.name ?? DEFAULT_BRANDING_NAME);
    setAppearance(appearanceFromSettings(initialSettings));
    setLogoSourceUrl(initialSettings?.logo_source_url ?? "");
    setLogoUrlChanged(false);
    setClearLogo(false);
    setLogoFile(null);
    setFontFile(null);
  }, [initialSettings]);

  useEffect(() => {
    if (!logoFile) {
      setLogoFilePreview(null);
      return;
    }
    const previewUrl = URL.createObjectURL(logoFile);
    setLogoFilePreview(previewUrl);
    return () => URL.revokeObjectURL(previewUrl);
  }, [logoFile]);

  const currentLogoUrl = settings?.logo_revision
    ? `/api/branding/logo?revision=${settings.logo_revision}`
    : null;

  function updateAppearance(patch: Partial<BrandingAppearance>) {
    setAppearance((current) => ({ ...current, ...patch }));
    setSaved(false);
    setError(null);
  }

  function applySettings(updated: AdminBrandingSettings, resetLogo = true) {
    setSettings(updated);
    setName(updated.name);
    setAppearance(appearanceFromSettings(updated));
    if (!resetLogo) return;
    setLogoSourceUrl(updated.logo_source_url ?? "");
    setLogoUrlChanged(false);
    setClearLogo(false);
    setLogoFile(null);
    if (fileInputRef.current) fileInputRef.current.value = "";
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!settings) return;

    const normalizedName = name.trim();
    if (normalizedName.length < 1 || normalizedName.length > 80 || /[\u0000-\u001f\u007f]/u.test(normalizedName)) {
      setError(panelT.invalid_name);
      return;
    }

    const normalizedLogoUrl = logoSourceUrl.trim();
    if (!logoFile && logoUrlChanged && !clearLogo && normalizedLogoUrl && !validLogoUrl(normalizedLogoUrl)) {
      setError(panelT.invalid_logo_url);
      return;
    }
    if (logoFile && !ALLOWED_LOGO_TYPES.has(logoFile.type)) {
      setError(panelT.unsupported_logo_image);
      return;
    }
    if (logoFile && logoFile.size > MAX_LOGO_BYTES) {
      setError(panelT.logo_file_too_large);
      return;
    }

    if (appearanceSupported) {
      const colors = [appearance.accent, appearance.accentMid, appearance.accentBright];
      if (colors.some((color) => !/^#[0-9a-f]{6}$/i.test(color.trim()))) {
        setError(panelT.invalid_accent);
        return;
      }
      if (appearance.font === "custom" && !appearance.customFontRevision) {
        setError(panelT.custom_font_missing);
        return;
      }
    }

    setPending(true);
    setSaved(false);
    setError(null);
    try {
      let latest = settings;
      if (logoFile) {
        const form = new FormData();
        form.append("file", logoFile);
        form.append("name", normalizedName);
        const response = await fetch("/api/cabinet/admin/settings/branding/logo", { method: "POST", body: form });
        const body = await response.json().catch(() => null);
        if (!response.ok) {
          const detail = typeof body?.detail === "string" ? body.detail : null;
          setError(errorMessage(detail, panelT) ?? t.common.save_error);
          return;
        }
        latest = parseBrandingAdminSnapshot(body as Record<string, unknown>);
      }

      const payload: AdminBrandingSettingsUpdate = { name: normalizedName };
      if (logoUrlChanged) payload.logo_source_url = clearLogo || !normalizedLogoUrl ? null : normalizedLogoUrl;
      if (latest.appearance_supported) Object.assign(payload, payloadAppearance(appearance));

      const response = await fetch("/api/cabinet/admin/settings/branding", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        const detail = typeof body?.detail === "string"
          ? body.detail
          : typeof body?.error === "string"
            ? body.error
            : null;
        setError(errorMessage(detail, panelT) ?? t.common.save_error);
        return;
      }

      applySettings(parseBrandingAdminSnapshot(body as Record<string, unknown>));
      setSaved(true);
      router.refresh();
    } catch {
      setError(t.common.save_error);
    } finally {
      setPending(false);
    }
  }

  async function uploadFont() {
    if (!fontFile) return;
    const isWoff2 = fontFile.name.toLowerCase().endsWith(".woff2")
      && (!fontFile.type || fontFile.type === "font/woff2" || fontFile.type === "application/font-woff2" || fontFile.type === "application/octet-stream");
    if (!isWoff2) {
      setError(panelT.unsupported_font_format);
      return;
    }
    if (fontFile.size > MAX_FONT_BYTES) {
      setError(panelT.font_file_too_large);
      return;
    }

    setFontUploading(true);
    setSaved(false);
    setError(null);
    try {
      const form = new FormData();
      form.append("file", fontFile);
      const response = await fetch("/api/cabinet/admin/settings/branding/font", { method: "POST", body: form });
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        const detail = typeof body?.detail === "string" ? body.detail : null;
        setError(errorMessage(detail, panelT) ?? panelT.font_upload_failed);
        return;
      }
      applySettings(parseBrandingAdminSnapshot(body as Record<string, unknown>), false);
      setFontFile(null);
      setSaved(true);
      router.refresh();
    } catch {
      setError(panelT.font_upload_failed);
    } finally {
      setFontUploading(false);
    }
  }

  if (!settings) {
    return (
      <Card>
        <div className="flex items-start gap-3">
          <Palette size={20} className="mt-0.5 shrink-0 text-accent-bright" />
          <div>
            <h2 className="text-base font-semibold">{panelT.heading}</h2>
            <p className="mt-1 text-sm text-muted-foreground" role="alert">{panelT.fetch_error}</p>
          </div>
        </div>
      </Card>
    );
  }

  return (
    <Can
      permission="admin.administration.branding.manage"
      fallback={<Card><p className="text-sm text-muted-foreground">{panelT.permission_denied}</p></Card>}
    >
    <form onSubmit={(event) => void save(event)} className="space-y-4">
      <Card>
        <div className="mb-5 flex items-start gap-3">
          <Palette size={20} className="mt-0.5 shrink-0 text-accent-bright" />
          <div>
            <h2 className="text-base font-semibold">{panelT.heading}</h2>
            <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{panelT.description}</p>
          </div>
        </div>

        <div className="space-y-4">
          <div>
            <label htmlFor="branding-name" className="mb-1.5 block text-xs text-muted-foreground">
              {panelT.name_label}
            </label>
            <input
              id="branding-name"
              type="text"
              value={name}
              onChange={(event) => {
                setName(event.target.value);
                setSaved(false);
                setError(null);
              }}
              maxLength={80}
              required
              disabled={pending}
              className={inputClass()}
            />
            <p className="mt-1 text-xs text-muted-foreground">{panelT.name_help}</p>
          </div>

          <div>
            <label htmlFor="branding-logo-url" className="mb-1.5 block text-xs text-muted-foreground">
              {panelT.logo_url_label}
            </label>
            <input
              id="branding-logo-url"
              type="url"
              value={logoSourceUrl}
              onChange={(event) => {
                setLogoSourceUrl(event.target.value);
                setLogoUrlChanged(true);
                setClearLogo(false);
                setLogoFile(null);
                if (fileInputRef.current) fileInputRef.current.value = "";
                setSaved(false);
                setError(null);
              }}
              maxLength={2048}
              placeholder={panelT.logo_url_placeholder}
              disabled={pending}
              className={inputClass()}
            />
          </div>

          <div>
            <label htmlFor="branding-logo-file" className="mb-1.5 block text-xs text-muted-foreground">
              {panelT.logo_upload_label}
            </label>
            <input
              ref={fileInputRef}
              id="branding-logo-file"
              type="file"
              accept="image/png,image/jpeg,image/webp"
              onChange={(event) => {
                const selected = event.currentTarget.files?.[0] ?? null;
                setLogoFile(selected);
                if (selected) {
                  setLogoSourceUrl(settings.logo_source_url ?? "");
                  setLogoUrlChanged(false);
                  setClearLogo(false);
                  setSaved(false);
                  setError(null);
                }
              }}
              disabled={pending}
              className={`${inputClass()} file:mr-3 file:rounded-md file:border-0 file:bg-muted file:px-3 file:py-1.5 file:text-xs file:text-foreground`}
            />
            <p className="mt-1 text-xs text-muted-foreground">
              {logoFile ? logoFile.name : panelT.logo_upload_help}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-4 rounded-lg border border-border bg-background/40 p-3">
            <div className="flex size-16 shrink-0 items-center justify-center rounded-md border border-border bg-background/60 p-2">
              {logoFilePreview ? (
                <img
                  src={logoFilePreview}
                  alt={panelT.logo_preview_label}
                  width={48}
                  height={48}
                  className="max-h-12 max-w-12 object-contain"
                />
              ) : (
                <BrandMark name={name || DEFAULT_BRANDING_NAME} logoUrl={currentLogoUrl} size={48} maxWidth={48} />
              )}
            </div>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium">{panelT.logo_preview_label}</p>
              <p className="mt-1 break-all text-xs text-muted-foreground">
                {logoFilePreview
                  ? logoFile?.name
                  : settings.logo_revision
                    ? currentLogoUrl
                    : panelT.logo_default_label}
              </p>
              {clearLogo && <p className="mt-1 text-xs text-muted-foreground">{panelT.logo_clear_pending}</p>}
            </div>
            {(settings.logo_source_url || settings.logo_revision) && (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                disabled={pending}
                onClick={() => {
                  setLogoSourceUrl("");
                  setLogoUrlChanged(true);
                  setClearLogo(true);
                  setLogoFile(null);
                  if (fileInputRef.current) fileInputRef.current.value = "";
                  setSaved(false);
                  setError(null);
                }}
              >
                {panelT.logo_clear_button}
              </Button>
            )}
          </div>
        </div>

        <BrandingAppearanceFields
          appearance={appearance}
          supported={appearanceSupported}
          customFontName={settings.customFontName}
          customFontRevision={settings.customFontRevision}
          fontFile={fontFile}
          fontUploading={fontUploading}
          disabled={pending}
          onChange={updateAppearance}
          onFontFile={(file) => {
            setFontFile(file);
            setSaved(false);
            setError(null);
          }}
          onFontUpload={() => void uploadFont()}
          t={panelT}
        />
      </Card>

      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" size="sm" disabled={pending || fontUploading}>
          {pending ? t.common.saving : t.common.save_button}
        </Button>
        {saved && <span className="text-sm text-muted-foreground" role="status">{t.common.saved_notice}</span>}
        {error && <span className="text-sm text-red-400" role="alert">{error}</span>}
      </div>
    </form>
    </Can>
  );
}
