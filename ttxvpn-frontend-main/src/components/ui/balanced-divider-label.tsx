interface BalancedDividerLabelProps {
  left: string;
  right: string;
  className?: string;
}

export function BalancedDividerLabel({ left, right, className }: BalancedDividerLabelProps) {
  return (
    <p
      aria-label={`${left} // ${right}`}
      className={`inline-grid grid-cols-[1fr_auto_1fr] items-center gap-x-2 ${className ?? ""}`}
    >
      <span aria-hidden className="text-right">
        {left}
      </span>
      <span aria-hidden>//</span>
      <span aria-hidden className="text-left">
        {right}
      </span>
    </p>
  );
}
