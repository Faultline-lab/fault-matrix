import React from "react";
import { InlineNotice } from "../ui/inline-notice";
import { getProvisionalText } from "../../lib/wording";

export interface ProvisionalBannerProps {
  /** null/undefined means not provisional: nothing renders. */
  provisional: boolean | null | undefined;
  reason: string | null | undefined;
}

/** The provisional banner: exact API wording, role="status". */
export function ProvisionalBanner({ provisional, reason }: ProvisionalBannerProps) {
  if (!provisional) return null;
  return (
    <InlineNotice kind="warning">{getProvisionalText(reason)}</InlineNotice>
  );
}

export interface WarningBannerProps {
  warnings?: string[] | null;
  reloadWarning?: string | null;
}

/** Server and reload warnings, one line each, role="alert". Never parsed as HTML. */
export function WarningBanner({ warnings, reloadWarning }: WarningBannerProps) {
  const items = [...(warnings ?? [])];
  if (reloadWarning) items.push(reloadWarning);
  if (items.length === 0) return null;

  return (
    <InlineNotice kind="error">
      <ul className="list-disc space-y-1 pl-4">
        {items.map((warning, index) => (
          <li key={index}>{warning}</li>
        ))}
      </ul>
    </InlineNotice>
  );
}
