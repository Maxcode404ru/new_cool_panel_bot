"use client";

import { useEffect, useState } from "react";
import { planLocationIconUrl } from "@/lib/plan-location-input";

interface PlanLocationIconProps {
  planId: number;
  locationId: number;
  iconRevision: number | null;
  alt: string;
}

export function PlanLocationIcon({ planId, locationId, iconRevision, alt }: PlanLocationIconProps) {
  const [failed, setFailed] = useState(false);
  const src = planLocationIconUrl(planId, locationId, iconRevision);

  useEffect(() => setFailed(false), [src]);

  if (!iconRevision || failed) {
    return <span aria-hidden="true" className="h-5 w-7 shrink-0 rounded border border-border bg-background/60" />;
  }

  return (
    <img
      src={src}
      alt={alt}
      width={28}
      height={20}
      referrerPolicy="no-referrer"
      onError={() => setFailed(true)}
      className="h-5 w-7 shrink-0 rounded border border-border object-cover"
    />
  );
}
