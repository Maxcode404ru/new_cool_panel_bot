import { cn } from "@/lib/utils";

export type ButtonVariant = "primary" | "secondary" | "ghost";
export type ButtonSize = "xs" | "sm" | "md" | "lg";

interface ButtonVariantsProps {
  variant?: ButtonVariant;
  size?: ButtonSize;
  className?: string;
}

// Kept separate from the client Button component so server components can
// render the same styles on links without importing a client boundary.
export function buttonVariants({ variant = "primary", size = "md", className }: ButtonVariantsProps = {}) {
  return cn(
    "inline-flex items-center justify-center gap-2 font-medium rounded-lg cursor-pointer select-none",
    "transition-[color,background-color,border-color,opacity,box-shadow] duration-300 ease-out motion-reduce:transition-none",
    // Press feedback is an instant whole-pixel shift: a transform scale would
    // rasterize the label into a stretched bitmap and blur it while animating.
    "active:translate-y-px disabled:active:translate-y-0",
    "focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-accent-bright focus-visible:ring-offset-2 focus-visible:ring-offset-background",
    "disabled:opacity-50 disabled:cursor-not-allowed",

    // ── variants ──
    variant === "primary" && ["bg-gradient-accent text-white", "hover:opacity-90"],
    variant === "secondary" && ["bg-transparent border border-border text-foreground", "hover:bg-muted hover:border-accent-mid"],
    variant === "ghost" && ["bg-transparent text-muted-foreground", "hover:text-foreground hover:bg-muted"],

    // ── sizes ──
    size === "xs" && "px-3 py-1.5 text-sm",
    size === "sm" && "px-4 py-2 text-sm",
    size === "md" && "px-5 py-2.5 text-sm",
    size === "lg" && "px-7 py-3.5 text-base",

    className
  );
}

export const quantityStepperButtonClass = buttonVariants({
  variant: "secondary",
  size: "xs",
  className: "h-7 w-7 rounded-md p-0 text-muted-foreground disabled:opacity-40",
});
