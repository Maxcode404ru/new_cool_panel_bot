"use client";

import { formatCurrency } from "@/lib/format";
import type { Locale } from "@/lib/i18n";
import { PaymentMethodIcon } from "@/components/cabinet/payment-method-icon";

export interface PaymentMethodGridItem {
  key: string;
  label: string;
  minAmountRub: number;
  note?: string;
  provider?: string;
  methodKey?: string;
}

interface PaymentMethodGridProps {
  items: PaymentMethodGridItem[];
  lang: Locale;
  usdRubRate: string | null;
  minAmountPrefix: string;
  onSelect: (key: string) => void;
}

export function PaymentMethodGrid({ items, lang, usdRubRate, minAmountPrefix, onSelect }: PaymentMethodGridProps) {
  return (
    <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
      {items.map((item) => (
        <button
          key={item.key}
          type="button"
          onClick={() => onSelect(item.key)}
          className="flex min-h-[68px] items-center gap-2 rounded-lg border border-border px-3 py-2.5 text-left text-xs hover:bg-muted hover:border-accent-mid transition-colors"
        >
          <PaymentMethodIcon provider={item.provider} methodKey={item.methodKey} label={item.label} />
          <span className="min-w-0 flex-1">
            <span className="block truncate font-medium">{item.label}</span>
            <span className="block text-[10px] text-muted-foreground">
              {minAmountPrefix} {formatCurrency(item.minAmountRub, lang, usdRubRate)}
            </span>
            {item.note && <span className="block text-[10px] text-accent-bright">{item.note}</span>}
          </span>
        </button>
      ))}
    </div>
  );
}
