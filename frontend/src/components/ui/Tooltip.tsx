"use client";

import { useId, useState, type ReactNode } from "react";

export type TooltipProps = {
  label: string;
  children: ReactNode;
};

/**
 * Accessible-by-default tooltip using the native title pattern: shows on
 * hover or keyboard focus, hides on blur or Escape. No dependency, no
 * portal, positioned absolutely above the child.
 */
export function Tooltip({ label, children }: TooltipProps) {
  const id = useId();
  const [open, setOpen] = useState(false);

  return (
    <span
      style={{ position: "relative", display: "inline-flex" }}
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
      onFocus={() => setOpen(true)}
      onBlur={() => setOpen(false)}
      onKeyDown={(e) => {
        if (e.key === "Escape") setOpen(false);
      }}
      aria-describedby={open ? id : undefined}
    >
      {children}
      {open && (
        <span
          role="tooltip"
          id={id}
          style={{
            position: "absolute",
            bottom: "100%",
            left: "50%",
            transform: "translate(-50%, -6px)",
            padding: "6px 8px",
            borderRadius: 6,
            background: "var(--slate-900)",
            color: "#fff",
            fontSize: 11,
            lineHeight: 1.3,
            whiteSpace: "nowrap",
            pointerEvents: "none",
            zIndex: 30,
          }}
        >
          {label}
        </span>
      )}
    </span>
  );
}