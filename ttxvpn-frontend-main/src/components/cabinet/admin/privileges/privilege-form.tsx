"use client";

import { useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import type { Translations } from "@/lib/i18n";
import type { AdminPlan, AdminPrivilege, AdminPrivilegeInput } from "@/lib/api";
import { PlanDiscountsEditor } from "@/components/cabinet/admin/privileges/plan-discounts-editor";
import { buttonVariants } from "@/components/ui/button-variants";

interface PrivilegeFormProps {
  mode: "create" | "edit";
  initialPrivilege?: AdminPrivilege;
  privilegeId?: number;
  plans: AdminPlan[] | null;
  t: Translations["admin_privileges"];
}

function emptyPrivilege(): AdminPrivilegeInput {
  return { name: "", auto_assign_min_topup: null, sort_order: 0, plan_discounts: [] };
}

function textInputClass() {
  return "w-full bg-background/60 border border-border rounded-md px-3 py-2 text-sm focus:outline-hidden focus:border-accent-mid";
}

export function PrivilegeForm({ mode, initialPrivilege, privilegeId, plans, t }: PrivilegeFormProps) {
  const router = useRouter();
  const [privilege, setPrivilege] = useState<AdminPrivilegeInput>(() =>
    initialPrivilege
      ? {
          name: initialPrivilege.name,
          auto_assign_min_topup: initialPrivilege.auto_assign_min_topup,
          sort_order: initialPrivilege.sort_order,
          plan_discounts: initialPrivilege.plan_discounts,
        }
      : emptyPrivilege()
  );
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function set<K extends keyof AdminPrivilegeInput>(key: K, value: AdminPrivilegeInput[K]) {
    setPrivilege((prev) => ({ ...prev, [key]: value }));
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setPending(true);
    setError(null);
    try {
      const url = mode === "create" ? "/api/cabinet/admin/privileges" : `/api/cabinet/admin/privileges/${privilegeId}`;
      const method = mode === "create" ? "POST" : "PATCH";
      const res = await fetch(url, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(privilege),
      });
      if (!res.ok) throw new Error("save failed");
      router.push("/admin/marketing/privileges");
    } catch {
      setError(t.save_error);
    } finally {
      setPending(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-6 max-w-2xl">
      <div>
        <label className="text-sm text-muted-foreground block mb-1.5">{t.field_name}</label>
        <input type="text" value={privilege.name} onChange={(e) => set("name", e.target.value)} className={textInputClass()} />
      </div>

      <div>
        <label className="text-sm text-muted-foreground block mb-1.5">{t.field_auto_assign_min_topup}</label>
        <input
          type="text"
          value={privilege.auto_assign_min_topup ?? ""}
          onChange={(e) => set("auto_assign_min_topup", e.target.value.trim() === "" ? null : e.target.value)}
          placeholder={t.field_auto_assign_placeholder}
          className={`w-48 ${textInputClass()}`}
        />
        <p className="text-xs text-muted-foreground mt-1">{t.field_auto_assign_hint}</p>
      </div>

      <div>
        <label className="text-sm text-muted-foreground block mb-1.5">{t.field_sort_order}</label>
        <input
          type="number"
          value={privilege.sort_order}
          onChange={(e) => set("sort_order", Number(e.target.value))}
          className={`w-32 ${textInputClass()}`}
        />
      </div>

      <div>
        <label className="text-sm text-muted-foreground block mb-2">{t.field_discounts_heading}</label>
        <PlanDiscountsEditor plans={plans} value={privilege.plan_discounts} onChange={(next) => set("plan_discounts", next)} t={t} />
      </div>

      {error && <p className="text-sm text-accent-bright">{error}</p>}

      <div className="flex items-center gap-3 pt-2">
        <button
          type="submit"
          disabled={pending}
          className={buttonVariants({ variant: "primary" })}
        >
          {pending ? t.saving : mode === "create" ? t.create_submit_button : t.save_button}
        </button>
        <button
          type="button"
          onClick={() => router.push("/admin/marketing/privileges")}
          className={buttonVariants({ variant: "secondary" })}
        >
          {t.cancel_button}
        </button>
      </div>
    </form>
  );
}
