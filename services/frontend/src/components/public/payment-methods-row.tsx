import { PaymentMethodIcon } from "@/components/cabinet/payment-method-icon";
import { publicPaymentMethodLabel } from "@/lib/payment-method-utils";
import { filterPaymentMethodsForScenario } from "@/lib/payment-dispatch";
import { getPaymentMethodIcon } from "@/lib/payment-method-icons";
import { cn } from "@/lib/utils";
import type { PublicPaymentMethod } from "@/lib/api";
import type { Locale } from "@/lib/i18n";

interface PaymentMethodsRowProps {
  methods: PublicPaymentMethod[];
  lang: Locale;
  className?: string;
}

/** Public payment methods rendered from backend data with approved local icons. */
export function PaymentMethodsRow({ methods, lang, className }: PaymentMethodsRowProps) {
  const visibleMethods = filterPaymentMethodsForScenario(methods, "public");
  if (visibleMethods.length === 0) return null;

  return (
    <ul className={cn("flex flex-wrap items-center justify-center gap-2.5", className)}>
      {visibleMethods.map((method) => {
        const label = publicPaymentMethodLabel(method, lang) || method.method_key;
        const hasIcon = getPaymentMethodIcon(method.provider, method.method_key, label) !== null;
        return (
          <li
            key={`${method.provider}-${method.method_key}`}
            title={label}
            className="flex h-12 w-12 items-center justify-center rounded-lg border border-border bg-muted/40 p-2"
          >
            {hasIcon ? (
              <>
                <PaymentMethodIcon
                  provider={method.provider}
                  methodKey={method.method_key}
                  label={label}
                />
                <span className="sr-only">{label}</span>
              </>
            ) : (
              <span className="text-center text-[10px] font-medium leading-tight text-muted-foreground">
                {label}
              </span>
            )}
          </li>
        );
      })}
    </ul>
  );
}
