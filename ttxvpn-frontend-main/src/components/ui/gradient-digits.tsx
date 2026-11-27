"use client";

import { useId } from "react";

interface GradientDigitsProps {
  value: string;
  className?: string;
}

export function GradientDigits({ value, className }: GradientDigitsProps) {
  const gradientId = useId();

  return (
    <svg
      viewBox="0 0 100 50"
      role="img"
      aria-label={value}
      className={`w-full h-auto aspect-[2/1] select-none ${className ?? ""}`}
    >
      <defs>
        <linearGradient id={gradientId} x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" style={{ stopColor: "var(--color-accent-bright)" }} />
          <stop offset="100%" style={{ stopColor: "color-mix(in srgb, var(--color-accent-bright) 62%, white)" }} />
        </linearGradient>
      </defs>
      <text
        x="50%"
        y="52%"
        textAnchor="middle"
        dominantBaseline="central"
        fontSize="38"
        className="font-bold tracking-tighter tabular-nums"
        fill={`url(#${gradientId})`}
      >
        {value}
      </text>
    </svg>
  );
}
