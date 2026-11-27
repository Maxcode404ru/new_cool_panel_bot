import Link from "next/link";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

interface MaintenanceActionLinkProps {
  href: string;
  disabled: boolean;
  className: string;
  children: ReactNode;
}

export function MaintenanceActionLink({ href, disabled, className, children }: MaintenanceActionLinkProps) {
  const resolvedClassName = cn(className, disabled && "pointer-events-none cursor-not-allowed opacity-40");

  if (disabled) {
    return (
      <span aria-disabled="true" className={resolvedClassName}>
        {children}
      </span>
    );
  }

  return (
    <Link href={href} className={resolvedClassName}>
      {children}
    </Link>
  );
}
