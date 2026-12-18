"use client";

import { useEffect, useRef } from "react";
import { Paintbrush, Type } from "lucide-react";
import { BRANDING_BACKGROUNDS, BRANDING_FONTS, type BrandingAppearance } from "@/lib/branding-appearance";
import type { Translations } from "@/lib/i18n";

interface BrandingAppearanceFieldsProps {
  appearance: BrandingAppearance;
  supported: boolean;
  customFontName: string | null;
  customFontRevision: number | null;
  fontFile: File | null;
  fontUploading: boolean;
  disabled: boolean;
  onChange: (patch: Partial<BrandingAppearance>) => void;
  onFontFile: (file: File | null) => void;
  onFontUpload: () => void;
  t: Translations["admin_settings"]["branding"];
}

function inputClass(): string {
  return "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid disabled:opacity-50";
}

function ColorField({
  id,
  label,
  value,
  disabled,
  t,
  onChange,
}: {
  id: string;
  label: string;
  value: string;
  disabled: boolean;
  t: Translations["admin_settings"]["branding"];
  onChange: (value: string) => void;
}) {
  const valid = /^#[0-9a-f]{6}$/i.test(value);
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block text-xs text-muted-foreground">{label}</label>
      <div className="flex items-center gap-2">
        <input
          type="color"
          aria-label={`${label}: ${t.accent_value_label}`}
          value={valid ? value : "#000000"}
          disabled={disabled}
          onChange={(event) => onChange(event.target.value)}
          className="h-9 w-10 shrink-0 cursor-pointer rounded-md border border-border bg-background/60 p-1 disabled:cursor-not-allowed disabled:opacity-50"
        />
        <input
          id={id}
          type="text"
          value={value}
          maxLength={7}
          spellCheck={false}
          autoComplete="off"
          disabled={disabled}
          onChange={(event) => onChange(event.target.value)}
          aria-invalid={!valid}
          className={`${inputClass()} font-mono text-xs uppercase`}
        />
      </div>
    </div>
  );
}

export function BrandingAppearanceFields({
  appearance,
  supported,
  customFontName,
  customFontRevision,
  fontFile,
  fontUploading,
  disabled,
  onChange,
  onFontFile,
  onFontUpload,
  t,
}: BrandingAppearanceFieldsProps) {
  const fontInputRef = useRef<HTMLInputElement>(null);
  const controlsDisabled = disabled || !supported;
  const fontLabels: Record<(typeof BRANDING_FONTS)[number]["value"], string> = {
    "geist-sans": t.font_geist_sans,
    "geist-mono": t.font_geist_mono,
    "geist-serif": t.font_geist_serif,
    "geist-pixel": t.font_geist_pixel,
    custom: t.font_custom,
  };

  useEffect(() => {
    if (fontInputRef.current) fontInputRef.current.value = "";
  }, [customFontRevision]);

  return (
    <div className="mt-4 border-t border-border/60 pt-4">
      <div className="mb-4 flex items-start gap-3">
        <Paintbrush size={20} className="mt-0.5 shrink-0 text-accent-bright" />
        <div>
          <h3 className="text-base font-semibold">{t.appearance_heading}</h3>
          <p className="mt-1 max-w-2xl text-sm text-muted-foreground">{t.appearance_description}</p>
        </div>
      </div>

      {!supported && (
        <p className="mb-4 rounded-md border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-500" role="status">
          {t.appearance_unsupported}
        </p>
      )}

      <fieldset disabled={controlsDisabled} className="space-y-4 disabled:opacity-60">
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="branding-theme" className="mb-1.5 block text-xs text-muted-foreground">{t.theme_label}</label>
            <select
              id="branding-theme"
              value={appearance.theme}
              onChange={(event) => onChange({ theme: event.target.value as BrandingAppearance["theme"] })}
              className={inputClass()}
            >
              <option value="auto">{t.theme_auto}</option>
              <option value="light">{t.theme_light}</option>
              <option value="dark">{t.theme_dark}</option>
            </select>
            <p className="mt-1 text-xs text-muted-foreground">{t.theme_help}</p>
          </div>

          <div>
            <label htmlFor="branding-background" className="mb-1.5 block text-xs text-muted-foreground">{t.background_label}</label>
            <select
              id="branding-background"
              value={appearance.background}
              onChange={(event) => onChange({ background: event.target.value as BrandingAppearance["background"] })}
              className={inputClass()}
            >
              {BRANDING_BACKGROUNDS.map((background) => (
                <option key={background} value={background}>
                  {background === "off"
                    ? t.background_off
                    : background === "starfield"
                      ? t.background_starfield
                      : t.background_constellation}
                </option>
              ))}
            </select>
            <p className="mt-1 text-xs text-muted-foreground">{t.background_help}</p>
          </div>
        </div>

        <div>
          <p className="mb-1.5 text-xs text-muted-foreground">{t.accents_heading}</p>
          <div className="grid gap-3 sm:grid-cols-3">
            <ColorField
              id="branding-accent"
              label={t.accent_label}
              value={appearance.accent}
              disabled={controlsDisabled}
              t={t}
              onChange={(accent) => onChange({ accent })}
            />
            <ColorField
              id="branding-accent-mid"
              label={t.accent_mid_label}
              value={appearance.accentMid}
              disabled={controlsDisabled}
              t={t}
              onChange={(accentMid) => onChange({ accentMid })}
            />
            <ColorField
              id="branding-accent-bright"
              label={t.accent_bright_label}
              value={appearance.accentBright}
              disabled={controlsDisabled}
              t={t}
              onChange={(accentBright) => onChange({ accentBright })}
            />
          </div>
          <p className="mt-1 text-xs text-muted-foreground">{t.accents_help}</p>
        </div>

        <div className="border-t border-border/60 pt-4">
          <div className="mb-4 flex items-start gap-3">
            <Type size={18} className="mt-0.5 shrink-0 text-accent-bright" />
            <div>
              <h4 className="text-sm font-semibold">{t.font_heading}</h4>
              <p className="mt-1 text-xs text-muted-foreground">{t.font_help}</p>
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="branding-font" className="mb-1.5 block text-xs text-muted-foreground">{t.font_label}</label>
              <select
                id="branding-font"
                value={appearance.font}
                onChange={(event) => onChange({ font: event.target.value as BrandingAppearance["font"] })}
                className={inputClass()}
              >
                {BRANDING_FONTS.map((font) => (
                  <option key={font.value} value={font.value} disabled={font.value === "custom" && !customFontRevision}>
                    {fontLabels[font.value]}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="branding-font-file" className="mb-1.5 block text-xs text-muted-foreground">{t.font_upload_label}</label>
              <input
                ref={fontInputRef}
                id="branding-font-file"
                type="file"
                accept=".woff2,font/woff2"
                disabled={controlsDisabled || fontUploading}
                onChange={(event) => onFontFile(event.currentTarget.files?.[0] ?? null)}
                className={`${inputClass()} file:mr-3 file:rounded-md file:border-0 file:bg-muted file:px-3 file:py-1.5 file:text-xs file:text-foreground`}
              />
              <div className="mt-2 flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  onClick={onFontUpload}
                  disabled={controlsDisabled || fontUploading || !fontFile}
                  className="rounded-md border border-border bg-muted px-3 py-1.5 text-xs text-foreground transition-colors hover:bg-muted/70 disabled:opacity-50"
                >
                  {fontUploading ? `${t.font_upload_button}…` : t.font_upload_button}
                </button>
                <span className="text-xs text-muted-foreground">
                  {customFontName
                    ? `${t.font_current}: ${customFontName}${customFontRevision ? ` #${customFontRevision}` : ""}`
                    : t.font_none}
                </span>
              </div>
              <p className="mt-1 text-xs text-muted-foreground">{t.font_upload_help}</p>
            </div>
          </div>
        </div>
      </fieldset>
    </div>
  );
}
