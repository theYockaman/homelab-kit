import type { BadgeVariant } from "@theyockaman/ui";

/** The message to show for a failed request. */
export function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

/** "just now", "5 min ago", "3 h ago", "Dec 3". */
export function ago(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return "never";
  const date = new Date(iso);
  const seconds = Math.round((now.getTime() - date.getTime()) / 1000);
  if (seconds < 45) return "just now";
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)} h ago`;
  const sameYear = date.getFullYear() === now.getFullYear();
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric", year: sameYear ? undefined : "numeric" });
}

/** "3d 4h" from seconds. */
export function uptime(seconds: number | null | undefined): string | null {
  if (seconds === null || seconds === undefined) return null;
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (days) return `${days}d ${hours}h`;
  if (hours) return `${hours}h ${minutes}m`;
  return `${minutes}m`;
}

/** "7.6 GB" from kilobytes. */
export function kb(value: number | null | undefined): string | null {
  if (value === null || value === undefined) return null;
  const units = ["KB", "MB", "GB", "TB"];
  let size = value;
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit += 1;
  }
  return `${size >= 10 ? size.toFixed(0) : size.toFixed(1)} ${units[unit]}`;
}

export const RUN_STATUS: Record<string, { label: string; variant: BadgeVariant }> = {
  queued: { label: "Queued", variant: "neutral" },
  running: { label: "Running", variant: "info" },
  succeeded: { label: "Done", variant: "success" },
  failed: { label: "Failed", variant: "danger" },
  cancelled: { label: "Cancelled", variant: "warning" },
  interrupted: { label: "Interrupted", variant: "warning" },
};

export function runStatus(status: string): { label: string; variant: BadgeVariant } {
  return RUN_STATUS[status] ?? { label: status, variant: "neutral" };
}

export function isFinished(status: string): boolean {
  return !["queued", "running"].includes(status);
}

/** The form's values without blank strings, so optional fields fall back to the server's defaults. */
export function withoutBlanks(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(withoutBlanks);
  if (value && typeof value === "object") {
    const out: Record<string, unknown> = {};
    for (const [key, item] of Object.entries(value)) {
      if (item === "" || item === null || item === undefined) continue;
      out[key] = withoutBlanks(item);
    }
    return out;
  }
  return value;
}
