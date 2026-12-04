import React, { useMemo, useRef, useState } from "react";
import { Dialog as RadixDialog } from "radix-ui";
import { Check, RotateCcw, Search, SlidersHorizontal, X } from "lucide-react";
import {
  MAX_EVIDENCE_CONFIGS,
  type EvidenceConfig,
} from "../../api/evidenceQueries";
import { cn } from "../../lib/cn";
import { Button } from "../ui/button";
import { StatusBadge } from "../ui/badge";
import { formatSetupDisplay } from "./evidenceModel";

export interface SetupPickerProps {
  availableConfigs: EvidenceConfig[];
  selectedIds: string[];
  hasExplicitSelection: boolean;
  factorKeys: string[];
  recommendedId?: string | null;
  incumbentId?: string | null;
  onChangeSelection: (nextIds: string[]) => void;
  onResetDefault: () => void;
}

export function SetupPicker({
  availableConfigs,
  selectedIds,
  hasExplicitSelection,
  factorKeys,
  recommendedId,
  incumbentId,
  onChangeSelection,
  onResetDefault,
}: SetupPickerProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds]);
  const atLimit = selectedIds.length >= MAX_EVIDENCE_CONFIGS;

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return availableConfigs;
    return availableConfigs.filter((cfg) => {
      const display = formatSetupDisplay(
        cfg,
        factorKeys,
        recommendedId,
        incumbentId
      );
      const hay = `${cfg.config_id} ${display.fullLabel} ${display.primary} ${display.secondary}`.toLowerCase();
      return hay.includes(q);
    });
  }, [availableConfigs, factorKeys, recommendedId, incumbentId, query]);

  const toggleConfig = (configId: string) => {
    if (selectedSet.has(configId)) {
      if (selectedIds.length <= 1) return;
      onChangeSelection(selectedIds.filter((id) => id !== configId));
      return;
    }
    if (atLimit) return;
    onChangeSelection([...selectedIds, configId]);
  };

  return (
    <RadixDialog.Root
      open={open}
      onOpenChange={(nextOpen) => {
        setOpen(nextOpen);
        if (!nextOpen) {
          setQuery("");
        }
      }}
    >
      <RadixDialog.Trigger asChild>
        <button
          type="button"
          aria-label={`Setups (${selectedIds.length} of ${MAX_EVIDENCE_CONFIGS} selected)`}
          className="inline-flex h-8 cursor-pointer touch-manipulation items-center justify-center gap-1.5 rounded-md border border-border-hairline bg-surface px-2.5 text-xs font-medium text-text-primary shadow-xs transition-colors hover:bg-surface-raised focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring focus-visible:ring-offset-2 focus-visible:ring-offset-canvas select-none"
        >
          <SlidersHorizontal aria-hidden="true" className="h-3.5 w-3.5 text-text-muted" />
          <span>Setups</span>
          <span className="rounded-sm bg-surface-raised px-1.5 py-px font-mono text-2xs tabular-nums text-text-secondary">
            {selectedIds.length}/{MAX_EVIDENCE_CONFIGS}
          </span>
        </button>
      </RadixDialog.Trigger>

      <RadixDialog.Portal>
        <RadixDialog.Overlay className="fixed inset-0 z-drawer bg-black/45" />
        <RadixDialog.Content
          onOpenAutoFocus={(event) => {
            event.preventDefault();
            searchInputRef.current?.focus();
          }}
          className="fixed left-1/2 top-1/2 z-modal flex max-h-[85vh] w-[calc(100vw-2rem)] max-w-lg -translate-x-1/2 -translate-y-1/2 flex-col overflow-hidden rounded-[10px] border border-border-hairline bg-surface text-text-primary shadow-dropdown focus:outline-none"
        >
          <div className="flex items-start justify-between gap-3 border-b border-border-hairline px-4 py-3">
            <div className="min-w-0">
              <RadixDialog.Title className="text-base font-semibold text-text-primary text-balance">
                Choose setups
              </RadixDialog.Title>
              <RadixDialog.Description className="mt-0.5 text-xs text-text-muted">
                Compare up to {MAX_EVIDENCE_CONFIGS} setups side by side. Default selects recommendation, incumbent, and next ranked.
              </RadixDialog.Description>
            </div>
            <RadixDialog.Close asChild>
              <button
                type="button"
                aria-label="Close setup picker"
                className="inline-flex h-7 w-7 shrink-0 cursor-pointer touch-manipulation items-center justify-center rounded-sm text-text-muted transition-colors hover:bg-surface-raised hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
              >
                <X aria-hidden="true" className="h-4 w-4" />
              </button>
            </RadixDialog.Close>
          </div>

          <div className="border-b border-border-hairline bg-surface-raised px-4 py-2.5 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-medium tabular-nums text-text-secondary">
                {selectedIds.length} of {MAX_EVIDENCE_CONFIGS} selected
                {atLimit ? `: maximum ${MAX_EVIDENCE_CONFIGS} setups reached` : ""}
              </span>
              {hasExplicitSelection && (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    onResetDefault();
                    setQuery("");
                    setOpen(false);
                  }}
                  className="h-7 px-2 text-xs"
                >
                  <RotateCcw aria-hidden="true" className="h-3 w-3" />
                  Reset to default
                </Button>
              )}
            </div>

            <label className="flex h-8 items-center gap-2 rounded-sm border border-border-default bg-surface px-2.5 text-text-muted focus-within:ring-2 focus-within:ring-focus-ring">
              <Search aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
              <input
                ref={searchInputRef}
                type="search"
                name="setup-filter"
                autoComplete="off"
                spellCheck={false}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Filter setups by option or ID…"
                aria-label="Filter setups"
                className="min-w-0 flex-1 bg-transparent text-xs text-text-primary outline-none placeholder:text-text-muted"
              />
            </label>
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-2">
            {filtered.length === 0 ? (
              <p className="px-3 py-6 text-center text-xs text-text-muted">
                No setups match your search.
              </p>
            ) : (
              <ul className="space-y-1">
                {filtered.map((cfg) => {
                  const checked = selectedSet.has(cfg.config_id);
                  const disabled = (!checked && atLimit) || (checked && selectedIds.length <= 1);
                  const display = formatSetupDisplay(
                    cfg,
                    factorKeys,
                    recommendedId,
                    incumbentId
                  );
                  const accessibleLabel = `${display.primary}${display.secondary ? ` ${display.secondary}` : ""} (${cfg.config_id})`;

                  return (
                    <li key={cfg.config_id}>
                      <label
                        className={cn(
                          "flex items-start gap-2.5 rounded-md border px-3 py-2 text-xs transition-colors has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-focus-ring has-[:focus-visible]:ring-offset-1",
                          checked
                            ? "border-accent bg-accent-subtle/50 text-text-primary"
                            : "border-transparent hover:bg-surface-raised text-text-primary",
                          disabled ? "cursor-not-allowed opacity-55" : "cursor-pointer"
                        )}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          disabled={disabled}
                          aria-label={accessibleLabel}
                          onChange={() => toggleConfig(cfg.config_id)}
                          className="peer sr-only"
                        />
                        <span
                          aria-hidden="true"
                          className={cn(
                            "mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-[3px] border peer-focus-visible:ring-2 peer-focus-visible:ring-focus-ring peer-focus-visible:ring-offset-1",
                            checked
                              ? "border-accent-solid bg-accent-solid text-on-accent"
                              : "border-border-default bg-surface"
                          )}
                        >
                          {checked && <Check className="h-3 w-3 stroke-[2.5]" />}
                        </span>
                        <span className="min-w-0 flex-1 space-y-0.5">
                          <span className="flex flex-wrap items-center gap-1.5">
                            {cfg.rank !== null && (
                              <span className="font-mono text-2xs font-semibold tabular-nums text-text-muted">
                                #{String(cfg.rank).padStart(2, "0")}
                              </span>
                            )}
                            <span className="font-semibold text-text-primary break-words">
                              {display.primary}
                            </span>
                            {display.isRecommended && (
                              <StatusBadge
                                kind="recommended"
                                label="recommended"
                                className="py-0 text-[9px]"
                              />
                            )}
                            {display.isIncumbent && (
                              <StatusBadge
                                kind="incumbent"
                                label="incumbent"
                                className="py-0 text-[9px]"
                              />
                            )}
                          </span>
                          {(display.secondary || display.primary !== cfg.config_id) && (
                            <span className="block text-2xs text-text-muted [overflow-wrap:anywhere]">
                              {display.secondary ? `${display.secondary} · ` : ""}
                              <span className="font-mono">{cfg.config_id}</span>
                            </span>
                          )}
                        </span>
                      </label>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          <div className="flex items-center justify-end gap-2 border-t border-border-hairline bg-surface-raised px-4 py-2.5">
            <RadixDialog.Close asChild>
              <Button type="button" variant="primary" size="sm">
                Done
              </Button>
            </RadixDialog.Close>
          </div>
        </RadixDialog.Content>
      </RadixDialog.Portal>
    </RadixDialog.Root>
  );
}
