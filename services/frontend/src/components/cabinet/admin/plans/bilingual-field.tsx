"use client";

import { useState } from "react";
import { cn } from "@/lib/utils";

interface BilingualFieldProps {
  label: string;
  valueRu: string;
  valueEn: string;
  onChangeRu: (value: string) => void;
  onChangeEn: (value: string) => void;
  multiline?: boolean;
  t: { lang_tab_ru: string; lang_tab_en: string };
}

export function BilingualField({
  label,
  valueRu,
  valueEn,
  onChangeRu,
  onChangeEn,
  multiline,
  t,
}: BilingualFieldProps) {
  const [tab, setTab] = useState<"ru" | "en">("ru");
  const value = tab === "ru" ? valueRu : valueEn;
  const onChange = tab === "ru" ? onChangeRu : onChangeEn;

  return (
    <div>
      <div className="flex items-center justify-between mb-1.5">
        <label className="text-sm text-muted-foreground">{label}</label>
        <div className="flex gap-1">
          {(["ru", "en"] as const).map((lang) => (
            <button
              key={lang}
              type="button"
              onClick={() => setTab(lang)}
              className={cn(
                "px-2 py-0.5 rounded-md text-xs border transition-colors",
                tab === lang
                  ? "border-accent-mid bg-muted text-foreground"
                  : "border-border text-muted-foreground hover:bg-muted"
              )}
            >
              {lang === "ru" ? t.lang_tab_ru : t.lang_tab_en}
            </button>
          ))}
        </div>
      </div>
      {multiline ? (
        <textarea
          value={value}
          onChange={(e) => onChange(e.target.value)}
          rows={3}
          className="w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid resize-none"
        />
      ) : (
        <input
          type="text"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className="w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid"
        />
      )}
    </div>
  );
}
