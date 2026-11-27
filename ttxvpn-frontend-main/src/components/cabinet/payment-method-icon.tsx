import { getPaymentMethodIcon } from "@/lib/payment-method-icons";
import { cn } from "@/lib/utils";

interface PaymentMethodIconProps {
  provider?: string;
  methodKey?: string;
  label: string;
  className?: string;
}

export function PaymentMethodIcon({ provider, methodKey, label, className }: PaymentMethodIconProps) {
  const src = getPaymentMethodIcon(provider, methodKey, label);

  if (!src) return null;

  return (
    <span className={cn("inline-flex h-8 w-8 shrink-0 items-center justify-center", className)} aria-hidden="true">
      <img src={src} alt="" width={32} height={32} className="h-8 w-8 object-contain" />
    </span>
  );
}
