/**
 * Compose class names, dropping falsy values.
 * No dependency on clsx/tailwind-merge — the primitives only ever
 * concatenate, never need to resolve conflicts.
 */
export function cn(
  ...values: Array<string | false | null | undefined>
): string {
  return values.filter(Boolean).join(" ");
}