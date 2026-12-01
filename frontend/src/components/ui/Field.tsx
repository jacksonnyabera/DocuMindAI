"use client";

import { useId, type ReactNode } from "react";
import { cn } from "@/lib/cn";

export type FieldProps = {
  label: string;
  htmlFor?: string;
  hint?: ReactNode;
  error?: string;
  required?: boolean;
  children: (props: {
    id: string;
    "aria-invalid": boolean;
    "aria-describedby": string | undefined;
  }) => ReactNode;
  className?: string;
};

export function Field({
    label,
    htmlFor,
    hint,
    error,
    required,
    children,
  className,
}:FieldProps) {
  const generated = useId();
  const id = htmlFor ?? generated;
  const errorId = error ? `${id}-error` : undefined;
  const hintId = !error && hint ? `${id}-hint` : undefined;
  const describedBy = errorId ?? hintId;

  return (
    <div className={cn("dm-field", className)}>
      <div className="dm-field__label-row">
        <label htmlFor={id} className="dm-field__label">
          {label}
          {required && (
            <span aria-hidden="true" style={{ marginLeft: 2 }}>
              *
            </span>
          )}
        </label>
        {hint && !error && (
          <span className="dm-field__hint" id={hintId}>
            {hint}
          </span>
        )}
      </div>

      {children({
        id,
        "aria-invalid": Boolean(error),
        "aria-describedby": describedBy,
      })}

      {error && (
        <p className="dm-field__error" id={errorId} role="alert">
          {error}
        </p>
      )}
    </div>
  );
}