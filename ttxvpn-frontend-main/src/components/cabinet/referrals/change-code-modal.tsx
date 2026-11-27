"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { Info } from "lucide-react";
import type { Translations } from "@/lib/i18n";
import {
  isValidCustomRefCode,
  hasInvalidCustomRefCodeChar,
  CUSTOM_REF_CODE_MIN_LENGTH,
  CUSTOM_REF_CODE_MAX_LENGTH,
} from "@/lib/referral";
import { buttonVariants } from "@/components/ui/button-variants";
import { Modal } from "@/components/ui/modal";

interface ChangeCodeModalProps {
  currentCode: string;
  codeKind: "auto" | "custom";
  t: Translations["referrals"];
  onClose: () => void;
}

interface ChangeCodeApiResponse {
  success: boolean;
  reason: "ok" | "taken" | "invalid_format" | "error";
}

export function ChangeCodeModal({ currentCode, codeKind, t, onClose }: ChangeCodeModalProps) {
  const router = useRouter();
  const [code, setCode] = useState(currentCode);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const charError = hasInvalidCustomRefCodeChar(code);

  function handleChange(value: string) {
    setCode(value.slice(0, CUSTOM_REF_CODE_MAX_LENGTH));
    setError(null);
  }



  async function submit() {
    const trimmed = code.trim();
    if (!isValidCustomRefCode(trimmed)) {
      setError(t.change_code_error_invalid);
      return;
    }
    if (trimmed === currentCode) {
      onClose();
      return;
    }
    setPending(true);
    setError(null);
    try {
      const res = await fetch("/api/cabinet/referral/code", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: trimmed }),
      });
      const data: ChangeCodeApiResponse = await res.json();
      if (data.success) {
        router.refresh();
        onClose();
        return;
      }
      setError(data.reason === "taken" ? t.change_code_error_taken : t.change_code_error_invalid);
    } catch {
      setError(t.change_code_error_generic);
    } finally {
      setPending(false);
    }
  }


  return (
    <Modal onClose={onClose} closeLabel={t.change_code_close_button}>
    <h2 className="text-base font-semibold mb-1">{t.change_code_heading}</h2>
    <p className="text-sm text-muted-foreground mb-4">{t.change_code_description}</p>

    <label className="text-xs text-muted-foreground block mb-1.5">{t.change_code_label}</label>
    <input
      type="text"
      value={code}
      onChange={(e) => handleChange(e.target.value.toUpperCase())}
      maxLength={CUSTOM_REF_CODE_MAX_LENGTH}
      disabled={pending}
      className="w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm uppercase focus:outline-hidden focus:border-accent-mid disabled:opacity-50"
    />
    <p className="text-xs text-muted-foreground mt-1.5">
      {code.trim().length}/{CUSTOM_REF_CODE_MAX_LENGTH}
    </p>

    <p className="flex items-start gap-1.5 text-xs text-muted-foreground mt-2">
      <Info size={13} className="shrink-0 mt-0.5" />
      <span>{codeKind === "auto" ? t.change_code_history_note_first : t.change_code_history_note_repeat}</span>
    </p>

    {(charError || error) && (
      <p className="text-xs text-accent-bright mt-2">{charError ? t.change_code_error_char : error}</p>
    )}

    <button
      type="button"
      onClick={submit}
      disabled={pending || charError || code.trim().length < CUSTOM_REF_CODE_MIN_LENGTH}
      className={buttonVariants({ variant: "primary", className: "mt-4 w-full disabled:opacity-40" })}
    >
      {pending ? t.change_code_saving : t.change_code_save_button}
    </button>
    </Modal>
  );
}
