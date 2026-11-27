interface XMarkIconProps {
  size?: number;
  className?: string;
}

export function XMarkIcon({ size = 18, className }: XMarkIconProps) {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width={size}
      height={size}
      viewBox="0 0 18 18"
      fill="none"
      className={className}
    >
      <line x1="14" y1="4" x2="4" y2="14" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" />
      <line x1="4" y1="4" x2="14" y2="14" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
