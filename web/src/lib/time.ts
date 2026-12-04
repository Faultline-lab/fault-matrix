const utcFormatter = new Intl.DateTimeFormat("en-US", {
  dateStyle: "medium",
  timeStyle: "medium",
  timeZone: "UTC",
});

export function formatUtc(iso: string | null | undefined): string {
  if (!iso || typeof iso !== "string") {
    return "unknown";
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return "unknown";
  }
  return `${utcFormatter.format(date)} UTC`;
}
