"use client";

import { useRef, useState } from "react";
import { Upload } from "lucide-react";
import type { Translations } from "@/lib/i18n";
import type { MigrationSessionOut } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { buttonVariants } from "@/components/ui/button-variants";

interface UploadStepProps {
  t: Translations["admin_migration"];
  onUploaded: (session: MigrationSessionOut) => void;
}

export function UploadStep({ t, onUploaded }: UploadStepProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [duplicateNotice, setDuplicateNotice] = useState<number | null>(null);

  async function handleFile(file: File) {
    setUploading(true);
    setError(null);
    setDuplicateNotice(null);
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await fetch("/api/cabinet/admin/migrations/bedolaga/upload", { method: "POST", body: form });
      const data = await res.json();
      if (!res.ok) {
        setError(t[`upload_error_${data.error}` as keyof Translations["admin_migration"]] ?? t.upload_error_generic);
        setUploading(false);
        return;
      }
      if (data.duplicate_of_session_id) {
        setDuplicateNotice(data.duplicate_of_session_id);
      }
      const sessionRes = await fetch(`/api/cabinet/admin/migrations/bedolaga/${data.session_id}`);
      if (!sessionRes.ok) {
        setError(t.upload_error_generic);
        setUploading(false);
        return;
      }
      onUploaded(await sessionRes.json());
    } catch {
      setError(t.upload_error_generic);
      setUploading(false);
    }
  }

  return (
    <Card padding="xl" className="text-center max-w-lg mx-auto">
      <Upload size={32} className="mx-auto mb-4 text-muted-foreground" />
      <h2 className="text-base font-semibold mb-2">{t.upload_heading}</h2>
      <p className="text-sm text-muted-foreground mb-6">{t.upload_description}</p>

      {duplicateNotice && (
        <p className="mb-4 text-xs text-amber-500">
          {t.upload_duplicate_notice.replace("{id}", String(duplicateNotice))}
        </p>
      )}
      {error && <p className="mb-4 text-xs text-accent-bright">{error}</p>}

      <input
        ref={inputRef}
        type="file"
        accept="application/json"
        className="hidden"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) handleFile(file);
          e.target.value = "";
        }}
      />
      <button
        type="button"
        onClick={() => inputRef.current?.click()}
        disabled={uploading}
        className={buttonVariants({ variant: "primary", className: "px-6 py-3" })}
      >
        {uploading ? t.uploading : t.upload_button}
      </button>
    </Card>
  );
}
