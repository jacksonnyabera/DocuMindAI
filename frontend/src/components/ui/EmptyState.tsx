import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

export type EmptyStateProps = {
  icon?: ReactNode;
  title: string;
  copy?: string;
  action?: ReactNode;
  className?: string;
};

export function EmptyState({
  icon,
  title,
  copy,
  action,
  className,
}: EmptyStateProps) {
  return (
    <div className={cn("dm-empty", className)}>
      {icon && (
        <div className="dm-empty__icon" aria-hidden="true">
          {icon}
        </div>
      )}
      <h3 className="dm-empty__title">{title}</h3>
      {copy && <p className="dm-empty__copy">{copy}</p>}
      {action}
    </div>
  );
}