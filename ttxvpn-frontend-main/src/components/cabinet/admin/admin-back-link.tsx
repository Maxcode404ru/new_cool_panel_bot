"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ChevronLeft } from "lucide-react";

interface AdminBackLinkProps {
  label: string;
}

export function AdminBackLink({ label }: AdminBackLinkProps) {
  const pathname = usePathname();
  if (pathname === "/admin") return null;

  return (
    <Link
      href="/admin"
      className="inline-flex items-center gap-1 text-xs text-muted-foreground transition-colors hover:text-foreground"
    >
      <ChevronLeft size={14} />
      {label}
    </Link>
  );
}
