import type { CSSProperties } from "react";
import { cn } from "@/lib/cn";

export type SkeletonProps = {
  width?: string | number;
  height?: string | number;
  radius?: string;
  className?: string;
  style?: CSSProperties;
};

export function Skeleton({
  width,
  height,
  radius,
  className,
  style,
}: SkeletonProps) {
  return (
    <span
      className={cn("dm-skeleton", className)}
      aria-hidden="true"
      style={{
        display: "block",
        width,
        height,
        borderRadius: radius,
        ...style,
      }}
    />
  );
}