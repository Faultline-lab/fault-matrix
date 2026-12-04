import React, { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useStatus } from "../api/queries";
import { formatUtc } from "../lib/time";
import { InlineNotice } from "../components/ui/inline-notice";

export function StatusWatcher() {
  const { data: status } = useStatus();
  const queryClient = useQueryClient();
  const lastSha256 = useRef<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    if (!status?.sha256) return;

    if (lastSha256.current === null) {
      lastSha256.current = status.sha256;
      return;
    }

    if (status.sha256 !== lastSha256.current) {
      lastSha256.current = status.sha256;
      queryClient.invalidateQueries();
      setNotice(`Results updated ${formatUtc(status.modified_utc)}`);
    }
  }, [status?.sha256, status?.modified_utc, queryClient]);

  if (!notice) {
    return null;
  }

  return (
    <InlineNotice kind="success" className="rounded-none border-x-0 border-t-0">
      {notice}
    </InlineNotice>
  );
}
