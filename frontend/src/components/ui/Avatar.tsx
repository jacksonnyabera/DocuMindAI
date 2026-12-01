import { cn } from "@/lib/cn";

export type AvatarSize = "sm" | "md" | "lg";

export type AvatarProps = {
  initials: string;
  size?: AvatarSize;
  title?: string;
  className?: string;
};

const SIZE_CLASS: Record<AvatarSize, string | undefined> = {
  sm: "dm-avatar--sm",
  md: undefined,
  lg: "dm-avatar--lg",
};

export function Avatar({
  initials,
  size = "md",
  title,
  className,
}: AvatarProps) {
  return (
    <span
      className={cn("dm-avatar", SIZE_CLASS[size], className)}
      title={title}
      aria-hidden={title ? undefined : "true"}
    >
      {initials}
    </span>
  );
}