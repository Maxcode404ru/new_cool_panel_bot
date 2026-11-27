import { cn } from "@/lib/utils";

interface BadgeProps {
  children: React.ReactNode;
  variant?: "default" | "accent" | "muted";
  className?: string;
}

export function Badge({ children, variant = "default", className }: BadgeProps) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-lg px-2.5 py-0.5 text-xs font-medium",
        variant === "default" && "bg-muted text-muted-foreground border border-border",
        variant === "accent" && "bg-accent/20 text-accent-bright border border-accent/30",
        variant === "muted" && "bg-muted/50 text-muted-foreground",
        className
      )}
    >
      {children}
    </span>
  );
}
