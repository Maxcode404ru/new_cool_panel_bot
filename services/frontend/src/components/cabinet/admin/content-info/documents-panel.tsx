"use client";

import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { formatDateTime } from "@/lib/format";
import { BilingualField } from "@/components/cabinet/admin/plans/bilingual-field";
import type { Translations, Locale } from "@/lib/i18n";
import type { AdminDocument, AdminDocumentInput } from "@/lib/api";
import { buttonVariants } from "@/components/ui/button-variants";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";

interface DocumentsPanelProps {
  documents: AdminDocument[] | null;
  lang: Locale;
  t: Translations["admin_content_info"];
}

function emptyDocument(): AdminDocumentInput {
  return { slug: "", name_ru: "", name_en: "", body_ru: "", body_en: "", sort_order: 0 };
}

function buttonPrimary() {
  return buttonVariants({ variant: "primary", size: "sm" });
}

function buttonSecondary() {
  return buttonVariants({ variant: "secondary", size: "sm" });
}

function textInputClass() {
  return "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid";
}

function DocumentForm({
  draft,
  onChange,
  isCreate,
  t,
  pending,
  onSave,
  onCancel,
}: {
  draft: AdminDocumentInput;
  onChange: (next: AdminDocumentInput) => void;
  isCreate: boolean;
  t: Translations["admin_content_info"];
  pending: boolean;
  onSave: () => void;
  onCancel: () => void;
}) {
  function set<K extends keyof AdminDocumentInput>(key: K, value: AdminDocumentInput[K]) {
    onChange({ ...draft, [key]: value });
  }

  return (
    <div className="space-y-3">
      {isCreate && (
        <div>
          <label className="text-sm text-muted-foreground block mb-1.5">{t.doc_field_slug}</label>
          <input
            type="text"
            value={draft.slug}
            onChange={(e) => set("slug", e.target.value)}
            placeholder={t.doc_field_slug_placeholder}
            className={`w-64 ${textInputClass()}`}
          />
          <p className="text-xs text-muted-foreground mt-1">{t.doc_field_slug_hint}</p>
        </div>
      )}
      <BilingualField
        label={t.doc_field_name}
        valueRu={draft.name_ru}
        valueEn={draft.name_en}
        onChangeRu={(v) => set("name_ru", v)}
        onChangeEn={(v) => set("name_en", v)}
        t={t}
      />
      <BilingualField
        label={t.doc_field_body}
        valueRu={draft.body_ru}
        valueEn={draft.body_en}
        onChangeRu={(v) => set("body_ru", v)}
        onChangeEn={(v) => set("body_en", v)}
        multiline
        t={t}
      />
      <div>
        <label className="text-sm text-muted-foreground block mb-1.5">{t.field_sort_order}</label>
        <input
          type="number"
          value={draft.sort_order}
          onChange={(e) => set("sort_order", Number(e.target.value))}
          className={`w-24 ${textInputClass()}`}
        />
      </div>
      <div className="flex items-center gap-3">
        <button type="button" onClick={onSave} disabled={pending} className={buttonPrimary()}>
          {pending ? t.saving : t.save_button}
        </button>
        <button type="button" onClick={onCancel} className={buttonSecondary()}>
          {t.cancel_button}
        </button>
      </div>
    </div>
  );
}

export function DocumentsPanel({ documents, lang, t }: DocumentsPanelProps) {
  const [items, setItems] = useState(documents ?? []);
  const [editingId, setEditingId] = useState<number | "new" | null>(null);
  const [draft, setDraft] = useState<AdminDocumentInput>(emptyDocument());
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function startEdit(doc: AdminDocument) {
    setEditingId(doc.id);
    setDraft({ slug: doc.slug, name_ru: doc.name_ru, name_en: doc.name_en, body_ru: doc.body_ru, body_en: doc.body_en, sort_order: doc.sort_order });
    setError(null);
  }

  function startCreate() {
    setEditingId("new");
    setDraft(emptyDocument());
    setError(null);
  }

  function cancel() {
    setEditingId(null);
    setError(null);
  }

  async function save() {
    setPending(true);
    setError(null);
    try {
      if (editingId === "new") {
        const res = await fetch("/api/cabinet/admin/documents", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(draft),
        });
        if (!res.ok) {
          const body = await res.json().catch(() => null);
          throw new Error(typeof body?.error === "string" ? body.error : "save_failed");
        }
        const created: AdminDocument = await res.json();
        setItems((prev) => [...prev, created]);
      } else if (typeof editingId === "number") {
        const { slug: _slug, ...rest } = draft;
        const res = await fetch(`/api/cabinet/admin/documents/${editingId}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(rest),
        });
        if (!res.ok) throw new Error("save_failed");
        const updated: AdminDocument = await res.json();
        setItems((prev) => prev.map((d) => (d.id === updated.id ? updated : d)));
      }
      setEditingId(null);
    } catch (err) {
      setError(err instanceof Error && err.message !== "save_failed" ? err.message : t.save_error);
    } finally {
      setPending(false);
    }
  }

  async function remove(doc: AdminDocument) {
    if (doc.is_default) return;
    if (!window.confirm(t.delete_confirm)) return;
    setPending(true);
    setError(null);
    try {
      const res = await fetch(`/api/cabinet/admin/documents/${doc.id}`, { method: "DELETE" });
      if (!res.ok) throw new Error("delete failed");
      setItems((prev) => prev.filter((d) => d.id !== doc.id));
    } catch {
      setError(t.action_error);
    } finally {
      setPending(false);
    }
  }

  if (documents === null) {
    return <p className="text-sm text-muted-foreground">{t.doc_unavailable}</p>;
  }

  return (
    <div className="space-y-3">
      {error && <p className="text-sm text-accent-bright">{error}</p>}
      {items.length === 0 && editingId !== "new" && <p className="text-sm text-muted-foreground">{t.doc_empty}</p>}

      <div className="space-y-2">
        {items.map((doc) => (
          <div key={doc.id} className="bg-muted/90 border border-border rounded-lg p-4">
            {editingId === doc.id ? (
              <DocumentForm draft={draft} onChange={setDraft} isCreate={false} t={t} pending={pending} onSave={save} onCancel={cancel} />
            ) : (
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex items-center gap-2 mb-1">
                    <span className="text-xs text-muted-foreground font-mono">{doc.slug}</span>
                    {doc.is_default && <Badge variant="default">{t.doc_default_badge}</Badge>}
                  </div>
                  <div className="text-sm font-semibold truncate">{lang === "ru" ? doc.name_ru : doc.name_en}</div>
                  <div className="text-xs text-muted-foreground mt-1">
                    {t.doc_updated_label}: {formatDateTime(doc.updated_at, lang)}
                  </div>
                </div>
                <div className="flex items-center gap-1 shrink-0">
                  <Can permission="admin.content.manage">
                    <button
                      type="button"
                      onClick={() => startEdit(doc)}
                      className="rounded-md border border-border px-2.5 py-1.5 text-xs text-muted-foreground transition-colors hover:text-foreground"
                    >
                      {t.edit_button}
                    </button>
                    {!doc.is_default && (
                      <button
                        type="button"
                        onClick={() => remove(doc)}
                        disabled={pending}
                        className="rounded-md border border-border px-2.5 py-1.5 text-xs text-muted-foreground transition-colors hover:text-accent-bright disabled:opacity-50"
                      >
                        {t.delete_button}
                      </button>
                    )}
                  </Can>
                </div>
              </div>
            )}
          </div>
        ))}
      </div>

      {editingId === "new" ? (
        <div className="bg-muted/90 border border-border rounded-lg p-4">
          <DocumentForm draft={draft} onChange={setDraft} isCreate t={t} pending={pending} onSave={save} onCancel={cancel} />
        </div>
      ) : (
        <Can permission="admin.content.manage">
          <button type="button" onClick={startCreate} className="text-sm text-muted-foreground transition-colors hover:text-foreground">
            {t.doc_add_button}
          </button>
        </Can>
      )}
    </div>
  );
}
