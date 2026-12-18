"use client";

import { Check } from "lucide-react";
import { cn } from "@/lib/utils";

interface CheckboxProps {
  id: string;
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  label: string;
  className?: string;
}

export function Checkbox({ id, checked, onCheckedChange, label, className }: CheckboxProps) {
  return (
    <label className={cn("group relative inline-flex shrink-0 cursor-pointer", className)}>
      <input
        id={id}
        type="checkbox"
        checked={checked}
        onChange={(event) => onCheckedChange(event.target.checked)}
        aria-label={label}
        className="peer sr-only"
      />
      <span
        aria-hidden="true"
        className={cn(
          "flex h-[18px] w-[18px] items-center justify-center rounded-[5px] border transition-[background-color,border-color,transform,box-shadow] duration-200 ease-out peer-focus-visible:ring-2 peer-focus-visible:ring-accent-bright peer-focus-visible:ring-offset-2 peer-focus-visible:ring-offset-background group-active:scale-90 motion-reduce:transition-none",
          checked
            ? "consent-check-pop border-transparent bg-gradient-accent text-white"
            : "border-border bg-background/60 text-transparent hover:border-accent-mid",
        )}
      >
        <Check
          size={12}
          strokeWidth={3}
          className={cn(
            "transition-[transform,opacity] duration-150 ease-out motion-reduce:transition-none",
            checked ? "scale-100 opacity-100" : "scale-0 opacity-0",
          )}
        />
      </span>
    </label>
  );
}
