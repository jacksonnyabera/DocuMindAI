import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

export type BadgeTone =
  | "success"
  | "warning"
  | "danger"
  | "info"
  | "neutral";

export type BadgeProps = {
  tone?: BadgeTone;
  dot?: boolean;
  children: ReactNode;
  className?: string;
};

const TONE_CLASS: Record<BadgeTone, string> = {
  success: "dm-badge--success",
  warning: "dm-badge--warning",
  danger: "dm-badge--danger",
  info: "dm-badge--info",
  neutral: "dm-badge--neutral",
};

export function Badge({
  tone = "neutral",
  dot = true,
  children,
  className,
}: BadgeProps) {
  return (
    <span className={cn("dm-badge", TONE_CLASS[tone], className)}>
      {dot && <span className="dm-badge__dot" aria-hidden="true" />}
      {children}
    </span>
  );
}