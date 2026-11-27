"use client";

import { type ButtonHTMLAttributes, forwardRef } from "react";
import { buttonVariants, type ButtonSize, type ButtonVariant } from "./button-variants";

// Re-export the server-safe helper for existing client components and callers.
export { buttonVariants } from "./button-variants";

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
}

const Button = forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant = "primary", size = "md", children, ...props }, ref) => {
    return (
      <button ref={ref} className={buttonVariants({ variant, size, className })} {...props}>
        {children}
      </button>
    );
  }
);

Button.displayName = "Button";
export { Button };
