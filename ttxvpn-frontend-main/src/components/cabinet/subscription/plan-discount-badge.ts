import { createElement } from "react";

interface PlanDiscountBadgeProps {
  percent: number | null;
  label: string;
}

export function PlanDiscountBadge({ percent, label }: PlanDiscountBadgeProps) {
  if (percent === null) return null;

  return createElement(
    "span",
    { className: "shrink-0 rounded-md border border-green-500/30 bg-green-500/10 px-2 py-1 text-[11px] font-semibold text-green-500" },
    label.replace("{percent}", String(percent)),
  );
}
