"use client";

import { formatCurrency } from "@/lib/format";
import type { Locale } from "@/lib/i18n";
import { PaymentMethodIcon } from "@/components/cabinet/payment-method-icon";

export interface PaymentMethodListItem {
  key: string;
  label: string;
  minAmountRub: number;
  note?: string;
  provider?: string;
  methodKey?: string;
}

interface PaymentMethodListProps {
  items: PaymentMethodListItem[];
  lang: Locale;
  usdRubRate: string | null;
  minAmountPrefix: string;
  onSelect: (key: string) => void;
}

export function PaymentMethodList({ items, lang, usdRubRate, minAmountPrefix, onSelect }: PaymentMethodListProps) {
  return (
    <div className="space-y-1.5">
      {items.map((item) => (
        <button
          key={item.key}
          type="button"
          onClick={() => onSelect(item.key)}
          className="w-full flex items-center justify-between gap-2 px-3 py-2.5 rounded-md text-sm border border-border hover:bg-muted hover:border-accent-mid transition-colors"
        >
          <span className="flex min-w-0 flex-1 items-center gap-2">
            <PaymentMethodIcon provider={item.provider} methodKey={item.methodKey} label={item.label} />
            <span className="min-w-0 flex-1">
              <span className="block truncate text-left">{item.label}</span>
              {item.note && <span className="block text-left text-[10px] text-accent-bright">{item.note}</span>}
            </span>
          </span>
          <span className="shrink-0 text-right text-xs text-muted-foreground">
            {minAmountPrefix} {formatCurrency(item.minAmountRub, lang, usdRubRate)}
          </span>
        </button>
      ))}
    </div>
  );
}
