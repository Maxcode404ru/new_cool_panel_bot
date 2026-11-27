import type { HTMLAttributes } from "react";
import { cn } from "@/lib/utils";

export type CardPadding = "none" | "sm" | "md" | "lg" | "xl";

const CARD_PADDING: Record<CardPadding, string> = {
  none: "",
  sm: "p-4",
  md: "p-5",
  lg: "p-6",
  xl: "p-8",
};

interface CardVariantsProps {
  padding?: CardPadding;
  className?: string;
}

export function cardVariants({ padding = "lg", className }: CardVariantsProps = {}) {
  return cn("bg-muted/90 border border-border rounded-xl", CARD_PADDING[padding], className);
}

type CardProps = HTMLAttributes<HTMLDivElement> & CardVariantsProps;

export function Card({ padding, className, ...props }: CardProps) {
  return <div className={cardVariants({ padding, className })} {...props} />;
}
