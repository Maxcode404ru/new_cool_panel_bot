"use client";

import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { BilingualField } from "@/components/cabinet/admin/plans/bilingual-field";
import { MarkdownContent } from "@/components/ui/markdown-content";
import { Switch } from "@/components/ui/switch";
import type { Translations } from "@/lib/i18n";
import type { AdminFaqItem, AdminFaqInput } from "@/lib/api";
import { buttonVariants } from "@/components/ui/button-variants";
import { Can } from "@/components/cabinet/admin/admin-permissions-provider";

interface FaqPanelProps {
  faq: AdminFaqItem[] | null;
  t: Translations["admin_content_info"];
}

function emptyFaq(): AdminFaqInput {
  return { question_ru: "", question_en: "", answer_ru: "", answer_en: "", sort_order: 0, is_active: true };
}

function buttonPrimary() {
  return buttonVariants({ variant: "primary", size: "sm" });
}

function buttonSecondary() {
  return buttonVariants({ variant: "secondary", size: "sm" });
}

function FaqForm({
  draft,
  onChange,
  t,
  pending,
  onSave,
  onCancel,
}: {
  draft: AdminFaqInput;
  onChange: (next: AdminFaqInput) => void;
  t: Translations["admin_content_info"];
  pending: boolean;
  onSave: () => void;
  onCancel: () => void;
}) {
  function set<K extends keyof AdminFaqInput>(key: K, value: AdminFaqInput[K]) {
    onChange({ ...draft, [key]: value });
  }

  return (
    <div className="space-y-3">
      <BilingualField
        label={t.faq_field_question}
        valueRu={draft.question_ru}
        valueEn={draft.question_en}
        onChangeRu={(v) => set("question_ru", v)}
        onChangeEn={(v) => set("question_en", v)}
        t={t}
      />
      <BilingualField
        label={t.faq_field_answer}
        valueRu={draft.answer_ru}
        valueEn={draft.answer_en}
        onChangeRu={(v) => set("answer_ru", v)}
        onChangeEn={(v) => set("answer_en", v)}
        multiline
        t={t}
      />
      <div className="flex items-center gap-4">
        <div>
          <label className="text-sm text-muted-foreground block mb-1.5">{t.field_sort_order}</label>
          <input
            type="number"
            value={draft.sort_order}
            onChange={(e) => set("sort_order", Number(e.target.value))}
            className="w-24 bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid"
          />
        </div>
        <div className="flex items-center justify-between gap-4 text-sm text-muted-foreground mt-6">
          <span>{t.faq_field_is_active}</span>
          <Switch checked={draft.is_active} onCheckedChange={(checked) => set("is_active", checked)} ariaLabel={t.faq_field_is_active} />
        </div>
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

export function FaqPanel({ faq, t }: FaqPanelProps) {
  const [items, setItems] = useState(faq ?? []);
  const [editingId, setEditingId] = useState<number | "new" | null>(null);
  const [draft, setDraft] = useState<AdminFaqInput>(emptyFaq());
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function startEdit(item: AdminFaqItem) {
    setEditingId(item.id);
    setDraft({
      question_ru: item.question_ru,
      question_en: item.question_en,
      answer_ru: item.answer_ru,
      answer_en: item.answer_en,
      sort_order: item.sort_order,
      is_active: item.is_active,
    });
    setError(null);
  }

  function startCreate() {
    setEditingId("new");
    setDraft(emptyFaq());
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
        const res = await fetch("/api/cabinet/admin/faq", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(draft),
        });
        if (!res.ok) throw new Error("save failed");
        const created: AdminFaqItem = await res.json();
        setItems((prev) => [...prev, created].sort((a, b) => a.sort_order - b.sort_order));
      } else if (typeof editingId === "number") {
        const res = await fetch(`/api/cabinet/admin/faq/${editingId}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(draft),
        });
        if (!res.ok) throw new Error("save failed");
        const updated: AdminFaqItem = await res.json();
        setItems((prev) => prev.map((i) => (i.id === updated.id ? updated : i)).sort((a, b) => a.sort_order - b.sort_order));
      }
      setEditingId(null);
    } catch {
      setError(t.save_error);
    } finally {
      setPending(false);
    }
  }

  async function remove(item: AdminFaqItem) {
    if (!window.confirm(t.delete_confirm)) return;
    setPending(true);
    setError(null);
    try {
      const res = await fetch(`/api/cabinet/admin/faq/${item.id}`, { method: "DELETE" });
      if (!res.ok) throw new Error("delete failed");
      setItems((prev) => prev.filter((i) => i.id !== item.id));
    } catch {
      setError(t.action_error);
    } finally {
      setPending(false);
    }
  }

  if (faq === null) {
    return <p className="text-sm text-muted-foreground">{t.faq_unavailable}</p>;
  }

  return (
    <div className="space-y-3">
      {error && <p className="text-sm text-accent-bright">{error}</p>}
      {items.length === 0 && editingId !== "new" && <p className="text-sm text-muted-foreground">{t.faq_empty}</p>}

      <div className="space-y-2">
        {items.map((item) => (
          <div key={item.id} className="bg-muted/90 border border-border rounded-lg p-4">
            {editingId === item.id ? (
              <FaqForm draft={draft} onChange={setDraft} t={t} pending={pending} onSave={save} onCancel={cancel} />
            ) : (
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  {!item.is_active && (
                    <div className="mb-1">
                      <Badge variant="muted">{t.faq_inactive_badge}</Badge>
                    </div>
                  )}
                  <div className="text-sm font-semibold truncate">{item.question_ru}</div>
                  <MarkdownContent className="text-xs text-muted-foreground mt-1 line-clamp-2">{item.answer_ru}</MarkdownContent>
                </div>
                <div className="flex items-center gap-1 shrink-0">
                  <Can permission="admin.content.manage">
                    <button
                      type="button"
                      onClick={() => startEdit(item)}
                      className="rounded-md border border-border px-2.5 py-1.5 text-xs text-muted-foreground transition-colors hover:text-foreground"
                    >
                      {t.edit_button}
                    </button>
                    <button
                      type="button"
                      onClick={() => remove(item)}
                      disabled={pending}
                      className="rounded-md border border-border px-2.5 py-1.5 text-xs text-muted-foreground transition-colors hover:text-accent-bright disabled:opacity-50"
                    >
                      {t.delete_button}
                    </button>
                  </Can>
                </div>
              </div>
            )}
          </div>
        ))}
      </div>

      {editingId === "new" ? (
        <div className="bg-muted/90 border border-border rounded-lg p-4">
          <FaqForm draft={draft} onChange={setDraft} t={t} pending={pending} onSave={save} onCancel={cancel} />
        </div>
      ) : (
        <Can permission="admin.content.manage">
          <button type="button" onClick={startCreate} className="text-sm text-muted-foreground transition-colors hover:text-foreground">
            {t.faq_add_button}
          </button>
        </Can>
      )}
    </div>
  );
}
