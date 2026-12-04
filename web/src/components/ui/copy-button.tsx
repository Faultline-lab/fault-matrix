import React from "react";
import { Copy } from "lucide-react";
import { Button } from "./button";

export interface CopyButtonProps {
  /** The text written to the clipboard. */
  text: string;
  /** Visible button label. */
  label?: string;
  copiedLabel?: string;
  failedLabel?: string;
  className?: string;
}

/** Copies to the clipboard and announces the outcome politely. */
export function CopyButton({
  text,
  label = "Copy",
  copiedLabel = "Copied",
  failedLabel = "Copy failed",
  className,
}: CopyButtonProps) {
  const [status, setStatus] = React.useState<"idle" | "copied" | "failed">("idle");

  React.useEffect(() => {
    if (status === "idle") return;
    const timer = window.setTimeout(() => setStatus("idle"), 3000);
    return () => window.clearTimeout(timer);
  }, [status]);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setStatus("copied");
    } catch {
      setStatus("failed");
    }
  };

  return (
    <span className={className}>
      <Button variant="ghost" size="sm" onClick={copy}>
        <Copy aria-hidden="true" className="h-3.5 w-3.5" />
        {label}
      </Button>
      <span aria-live="polite" className="ml-1 text-xs font-medium">
        {status === "copied" && (
          <span className="text-status-met-text">{copiedLabel}</span>
        )}
        {status === "failed" && (
          <span className="text-status-failed-text">{failedLabel}</span>
        )}
      </span>
    </span>
  );
}
