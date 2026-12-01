"use client";

import {
  forwardRef,
  type ButtonHTMLAttributes,
  type ReactNode,
} from "react";
import { cn } from "@/lib/cn";

type Variant = "primary" | "secondary" | "ghost" | "destructive";
type Size = "sm" | "md" | "lg";

export type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant;
  size?: Size;
  loading?: boolean;
  block?: boolean;
  leadingIcon?: ReactNode;
  trailingIcon?: ReactNode;
};

const VARIANT_CLASS: Record<Variant, string> = {
  primary: "dm-btn--primary",
  secondary: "dm-btn--secondary",
  ghost: "dm-btn--ghost",
  destructive: "dm-btn--destructive",
};

const SIZE_CLASS: Record<Size, string> = {
  sm: "dm-btn--sm",
  md: "dm-btn--md",
  lg: "dm-btn--lg",
};

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(
  function Button(
    {
      variant = "primary",
      size = "md",
      loading = false,
      block = false,
      leadingIcon,
      trailingIcon,
      disabled,
      className,
      children,
      type = "button",
      ...rest
    },
    ref,
  ) {
    return (
      <button
        ref={ref}
        type={type}
        disabled={disabled || loading}
        aria-busy={loading || undefined}
        className={cn(
          "dm-btn",
          VARIANT_CLASS[variant],
          SIZE_CLASS[size],
          block && "dm-btn--block",
          className,
        )}
        {...rest}
      >
        {loading ? (
          <span className="dm-btn__spinner" aria-hidden="true" />
        ) : (
          leadingIcon
        )}
        {children}
        {!loading && trailingIcon}
      </button>
    );
  },
);