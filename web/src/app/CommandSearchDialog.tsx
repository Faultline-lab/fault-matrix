import React, { useState, useEffect, useRef, useMemo } from "react";
import { Dialog } from "radix-ui";
import { useNavigate } from "react-router";
import { Search, Compass, Layers, Sliders, ExternalLink, History } from "lucide-react";
import { cn } from "../lib/cn";
import { useStoredLeaderboard } from "../api/whatIfQueries";
import { RUNS_PAGE_SIZE, useAllWorkspaceRuns } from "../api/workspaceQueries";
import { formatUtc } from "../lib/time";
import { useNavGroups } from "./Shell";

interface SearchItem {
  id: string;
  name: string;
  tag: string;
  to: string;
  category: "page" | "setup" | "run";
}

interface CommandSearchDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

function isElementVisible(el: HTMLElement): boolean {
  if (!el.isConnected) return false;
  let curr: HTMLElement | null = el;
  while (curr) {
    if (curr.hidden || curr.getAttribute("aria-hidden") === "true") {
      return false;
    }
    const style = window.getComputedStyle(curr);
    if (
      style.display === "none" ||
      style.visibility === "hidden" ||
      style.visibility === "collapse"
    ) {
      return false;
    }
    curr = curr.parentElement;
  }
  return true;
}

export function CommandSearchDialog({ open, onOpenChange }: CommandSearchDialogProps) {
  const openerRef = useRef<HTMLElement | null>(null);
  const wasOpenRef = useRef(false);

  // Capture the focused element at the moment the dialog transitions open,
  // before the modal mounts and moves focus to its search input.
  if (open && !wasOpenRef.current && typeof document !== "undefined") {
    const active = document.activeElement;
    openerRef.current =
      active instanceof HTMLElement &&
      active !== document.body &&
      active !== document.documentElement
        ? active
        : null;
  }

  useEffect(() => {
    const wasOpen = wasOpenRef.current;
    wasOpenRef.current = open;
    if (wasOpen && !open) {
      const opener = openerRef.current;
      openerRef.current = null;
      const target =
        opener && isElementVisible(opener)
          ? opener
          : document.getElementById("content") ?? document.querySelector("main");
      if (target instanceof HTMLElement) {
        target.focus();
      }
    }
  }, [open]);

  if (!open) {
    return null;
  }
  return <CommandSearchDialogModal open={open} onOpenChange={onOpenChange} />;
}

function CommandSearchDialogModal({ open, onOpenChange }: CommandSearchDialogProps) {
  const [query, setQuery] = useState("");
  const [selectedIndex, setSelectedIndex] = useState(0);
  const navigate = useNavigate();
  const navGroups = useNavGroups();
  const { data: leaderboard } = useStoredLeaderboard();
  const { data: workspaceRuns } = useAllWorkspaceRuns();
  const inputRef = useRef<HTMLInputElement>(null);

  // Reset state when opening
  useEffect(() => {
    if (open) {
      setQuery("");
      setSelectedIndex(0);
      const timer = setTimeout(() => inputRef.current?.focus(), 10);
      return () => clearTimeout(timer);
    }
  }, [open]);

  // Combine pages and setup options
  const allItems = useMemo<SearchItem[]>(() => {
    const items: SearchItem[] = [];

    // Pages from nav groups
    for (const group of navGroups) {
      for (const item of group.items) {
        if (item.to) {
          items.push({
            id: `page-${item.to}`,
            name: item.label,
            tag: "Page",
            to: item.to,
            category: "page",
          });
        }
      }
    }

    // Setups from leaderboard
    if (leaderboard?.items) {
      for (const setup of leaderboard.items) {
        const optionParts = setup.options ? Object.entries(setup.options).map(([k, v]) => `${k}: ${v}`) : [];
        const optionsSummary = optionParts.join(" · ") || setup.config_id;
        items.push({
          id: `setup-${setup.config_id}`,
          name: optionsSummary,
          tag: setup.rank ? `Rank ${setup.rank}` : "Setup",
          to: `/config/${encodeURIComponent(setup.config_id)}`,
          category: "setup",
        });
      }
    }

    // Workspace runs, newest first from the API.
    if (workspaceRuns?.items) {
      workspaceRuns.items.forEach((run, index) => {
        // The run page lists the same order, so its index is the row offset.
        const offset = Math.floor(index / RUNS_PAGE_SIZE) * RUNS_PAGE_SIZE;
        items.push({
          id: `run-${run.run_id}`,
          name: `${run.name} · ${run.project} · ${formatUtc(run.created_utc)}`,
          tag: "Run",
          to: `/runs?run=${encodeURIComponent(run.run_id)}${offset > 0 ? `&offset=${offset}` : ""}`,
          category: "run",
        });
      });
    }

    return items;
  }, [navGroups, leaderboard?.items, workspaceRuns?.items]);

  // Filter items. Cap the rendered list; narrow the query to reach the rest.
  const filteredItems = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return allItems.slice(0, 20);
    return allItems
      .filter(
        (item) => item.name.toLowerCase().includes(q) || item.tag.toLowerCase().includes(q)
      )
      .slice(0, 50);
  }, [allItems, query]);

  // Keep selected index within bounds
  useEffect(() => {
    setSelectedIndex(0);
  }, [filteredItems]);

  const handleSelect = (item: SearchItem) => {
    onOpenChange(false);
    navigate(item.to);
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setSelectedIndex((prev) => (prev + 1 < filteredItems.length ? prev + 1 : prev));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setSelectedIndex((prev) => (prev - 1 >= 0 ? prev - 1 : 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (filteredItems[selectedIndex]) {
        handleSelect(filteredItems[selectedIndex]);
      }
    }
  };

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-modal-backdrop bg-black/50 backdrop-blur-xs transition-opacity" />
        <Dialog.Content
          aria-describedby="search-dialog-description"
          onCloseAutoFocus={(e) => {
            e.preventDefault();
          }}
          className="fixed left-1/2 top-[18%] -translate-x-1/2 z-modal w-[90vw] max-w-lg rounded-xl border border-border-hairline bg-surface p-0 shadow-popup overflow-hidden focus:outline-none"
        >
          <Dialog.Title className="sr-only">Search workspace</Dialog.Title>
          <Dialog.Description id="search-dialog-description" className="sr-only">
            Search pages, runs or setups
          </Dialog.Description>

          <div className="flex items-center gap-2.5 border-b border-border-hairline px-3.5 py-2.5">
            <Search className="h-4 w-4 shrink-0 text-text-muted" aria-hidden="true" />
            <input
              ref={inputRef}
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Search pages, runs, evidence or setups…"
              aria-label="Search workspace"
              className="flex-1 rounded-sm bg-transparent text-sm text-text-primary placeholder:text-text-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
            />
            <kbd className="rounded border border-border-hairline bg-surface-raised px-1.5 py-0.5 text-[10px] font-mono text-text-muted">
              ESC
            </kbd>
          </div>

          <div className="max-h-[340px] overflow-y-auto p-1.5">
            {filteredItems.length === 0 ? (
              <p className="px-3 py-6 text-center text-xs text-text-muted">
                No matching pages, runs or setups.
              </p>
            ) : (
              <ul role="listbox" aria-label="Search results" className="space-y-0.5">
                {filteredItems.map((item, index) => {
                  const isSelected = index === selectedIndex;
                  return (
                    <li
                      key={item.id}
                      role="option"
                      aria-selected={isSelected}
                      onClick={() => handleSelect(item)}
                      onMouseEnter={() => setSelectedIndex(index)}
                      className={cn(
                        "flex items-center gap-2.5 rounded-md px-3 py-2 text-xs cursor-pointer transition-colors",
                        isSelected
                          ? "bg-accent-solid-hover font-medium text-on-accent"
                          : "text-text-primary hover:bg-surface-raised"
                      )}
                    >
                      {item.category === "page" ? (
                        <Compass className="h-3.5 w-3.5 shrink-0 opacity-70" aria-hidden="true" />
                      ) : item.category === "run" ? (
                        <History className="h-3.5 w-3.5 shrink-0 opacity-70" aria-hidden="true" />
                      ) : (
                        <Sliders className="h-3.5 w-3.5 shrink-0 opacity-70" aria-hidden="true" />
                      )}
                      <span className="truncate flex-1">{item.name}</span>
                      <span
                        className={cn(
                          "rounded border px-1 text-[10px]",
                          isSelected
                            ? "border-on-accent/40 text-on-accent"
                            : "border-border-hairline bg-surface-raised text-text-muted"
                        )}
                      >
                        {item.tag}
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
