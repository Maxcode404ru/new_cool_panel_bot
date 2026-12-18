"use client";

import { useEffect, useState } from "react";
import { planDisplayName } from "@/lib/plan-name";

interface PlanNameProps {
  name: string;
  planId?: number | null;
  iconRevision?: number | null;
  className?: string;
}

export function PlanName({ name, planId, iconRevision, className }: PlanNameProps) {
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [planId, iconRevision]);
  const hasIcon = !failed && Number.isInteger(planId) && planId! > 0 &&
    Number.isInteger(iconRevision) && iconRevision! > 0;

  return (
    <span className={`inline-flex min-w-0 items-center gap-2 ${className ?? ""}`}>
      {hasIcon && (
        <img
          src={`/api/cabinet/plans/${planId}/icon?v=${iconRevision}`}
          alt=""
          width={24}
          height={24}
          className="h-6 w-6 shrink-0 object-contain"
          onError={() => setFailed(true)}
        />
      )}
      <span className="min-w-0 break-words">{planDisplayName(name, hasIcon)}</span>
    </span>
  );
}
