import type { ReactNode } from "react";

interface IconsaxIconProps {
  size?: number;
  className?: string;
  children: ReactNode;
}

function IconsaxIcon({ size = 16, className, children }: IconsaxIconProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden="true"
      focusable="false"
      stroke="currentColor"
      strokeWidth={1.5}
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {children}
    </svg>
  );
}

export function IconsaxEye({ size, className }: Omit<IconsaxIconProps, "children">) {
  return (
    <IconsaxIcon size={size} className={className}>
      <path d="M15.58 12C15.58 13.98 13.98 15.58 12 15.58C10.02 15.58 8.42004 13.98 8.42004 12C8.42004 10.02 10.02 8.42004 12 8.42004C13.98 8.42004 15.58 10.02 15.58 12Z" />
      <path d="M12 20.27C15.53 20.27 18.82 18.19 21.11 14.59C22.01 13.18 22.01 10.81 21.11 9.39997C18.82 5.79997 15.53 3.71997 12 3.71997C8.46997 3.71997 5.17997 5.79997 2.88997 9.39997C1.98997 10.81 1.98997 13.18 2.88997 14.59C5.17997 18.19 8.46997 20.27 12 20.27Z" />
    </IconsaxIcon>
  );
}

export function IconsaxEyeSlash({ size, className }: Omit<IconsaxIconProps, "children">) {
  return (
    <IconsaxIcon size={size} className={className}>
      <path d="M14.53 9.47004L9.47004 14.53C8.82004 13.88 8.42004 12.99 8.42004 12C8.42004 10.02 10.02 8.42004 12 8.42004C12.99 8.42004 13.88 8.82004 14.53 9.47004Z" />
      <path d="M17.82 5.76998C16.07 4.44998 14.07 3.72998 12 3.72998C8.46997 3.72998 5.17997 5.80998 2.88997 9.40998C1.98997 10.82 1.98997 13.19 2.88997 14.6C3.67997 15.84 4.59997 16.91 5.59997 17.77" />
      <path d="M8.42004 19.5301C9.56004 20.0101 10.77 20.2701 12 20.2701C15.53 20.2701 18.82 18.1901 21.11 14.5901C22.01 13.1801 22.01 10.8101 21.11 9.40005C20.78 8.88005 20.42 8.39005 20.05 7.93005" />
      <path d="M15.5099 12.7C15.2499 14.11 14.0999 15.26 12.6899 15.52" />
      <path d="M9.47 14.53L2 22" />
      <path d="M22 2L14.53 9.47" />
    </IconsaxIcon>
  );
}

export function IconsaxCopy({ size, className }: Omit<IconsaxIconProps, "children">) {
  return (
    <IconsaxIcon size={size} className={className}>
      <path d="M16 12.9V17.1C16 20.6 14.6 22 11.1 22H6.9C3.4 22 2 20.6 2 17.1V12.9C2 9.4 3.4 8 6.9 8H11.1C14.6 8 16 9.4 16 12.9Z" />
      <path d="M22 6.9V11.1C22 14.6 20.6 16 17.1 16H16V12.9C16 9.4 14.6 8 11.1 8H8V6.9C8 3.4 9.4 2 12.9 2H17.1C20.6 2 22 3.4 22 6.9Z" />
    </IconsaxIcon>
  );
}

export function IconsaxScanBarcode({ size, className }: Omit<IconsaxIconProps, "children">) {
  return (
    <IconsaxIcon size={size} className={className}>
      <path d="M8 3H6.5C4.57 3 3 4.57 3 6.5V8" />
      <path d="M16 3H17.5C19.43 3 21 4.57 21 6.5V8" />
      <path d="M21 16V17.5C21 19.43 19.43 21 17.5 21H16" />
      <path d="M8 21H6.5C4.57 21 3 19.43 3 17.5V16" />
      <path d="M7 8V16" />
      <path d="M10 8V16" />
      <path d="M14 8V16" />
      <path d="M17 8V16" />
    </IconsaxIcon>
  );
}
