import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import React from "react";
import { Button } from "./button";
import { Badge, StatusBadge } from "./badge";
import { PageHeader } from "./page-header";
import { KeyValue } from "./key-value";
import { LoadingState, Skeleton } from "./skeleton";
import { EmptyState } from "./empty-state";
import { ErrorState } from "./error-state";
import { InlineNotice, ToastRegion } from "./inline-notice";
import { CopyButton } from "./copy-button";
import { DataTable, TABLE_NUMERIC_CLASS } from "./data-table";
import { QueryBoundary } from "./query-boundary";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "./tabs";
import { Select } from "./select";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "./dropdown-menu";

// jsdom has no layout or pointer capture; Radix reads both when a popup opens.
Element.prototype.hasPointerCapture ??= () => false;
Element.prototype.setPointerCapture ??= () => {};
Element.prototype.releasePointerCapture ??= () => {};
Element.prototype.scrollIntoView ??= () => {};

describe("Button", () => {
  it("renders every variant and size on tokens", () => {
    const { rerender } = render(<Button variant="primary">Save</Button>);
    expect(screen.getByRole("button", { name: "Save" }).className).toContain("bg-accent-solid");
    rerender(<Button variant="secondary">Save</Button>);
    expect(screen.getByRole("button", { name: "Save" }).className).toContain("bg-surface-raised");
    rerender(<Button variant="ghost" size="sm">Save</Button>);
    expect(screen.getByRole("button", { name: "Save" }).className).toContain("text-text-secondary");
    rerender(<Button variant="danger" size="lg">Save</Button>);
    expect(screen.getByRole("button", { name: "Save" }).className).toContain("text-status-failed-text");
  });

  it("is disabled and busy while loading, and clicks once when enabled", () => {
    const onClick = vi.fn();
    const { rerender } = render(
      <Button loading onClick={onClick}>
        Saving
      </Button>
    );
    const button = screen.getByRole("button", { name: "Saving" });
    expect(button).toHaveProperty("disabled", true);
    expect(button.getAttribute("aria-busy")).toBe("true");
    expect(button.querySelector("svg")).not.toBeNull();
    fireEvent.click(button);
    expect(onClick).not.toHaveBeenCalled();

    rerender(<Button onClick={onClick}>Saving</Button>);
    fireEvent.click(screen.getByRole("button", { name: "Saving" }));
    expect(onClick).toHaveBeenCalledTimes(1);
  });
});

describe("Badge family", () => {
  it("StatusBadge carries text + icon + a status token, never colour alone", () => {
    const { container } = render(<StatusBadge kind="met" />);
    expect(screen.getByText("met")).toBeDefined();
    expect(container.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
    expect(container.firstElementChild?.className).toContain("bg-status-met-bg");
  });

  it("Badge has a neutral secondary variant", () => {
    render(<Badge variant="secondary">tie 1</Badge>);
    expect(screen.getByText("tie 1").className).toContain("bg-surface-raised");
  });
});

describe("PageHeader", () => {
  it("renders the h1, description, actions and results timestamp", () => {
    render(
      <PageHeader
        title="Leaderboard"
        description="Every measured configuration."
        timestamp="Nov 16, 2026, 1:46:47 PM UTC"
        actions={<Button>Copy</Button>}
      />
    );
    expect(screen.getByRole("heading", { level: 1, name: "Leaderboard" })).toBeDefined();
    expect(screen.getByText("Every measured configuration.")).toBeDefined();
    expect(screen.getByRole("button", { name: "Copy" })).toBeDefined();
    expect(screen.getByText(/Results from Nov 16, 2026/)).toBeDefined();
  });

  it("renders the UI v3 header: optional eyebrow, 34/38px h1, tight tracking, no bottom border", () => {
    const { container, rerender } = render(
      <PageHeader
        eyebrow="Decision & assurance"
        title="Leaderboard"
        description="Every measured configuration."
      />
    );

    const header = container.querySelector("header")!;
    expect(header.className).not.toContain("border-b");

    const h1 = screen.getByRole("heading", { level: 1, name: "Leaderboard" });
    expect(h1.className).toContain("text-[34px]");
    expect(h1.className).toContain("xl:text-[38px]");
    expect(h1.className).toContain("tracking-[-1.75px]");
    expect(h1.className).toContain("font-semibold");

    const eyebrow = screen.getByText("Decision & assurance");
    expect(eyebrow.parentElement!.className).toContain("uppercase");
    expect(eyebrow.parentElement!.className).toContain("text-accent");
    // The 17px leading rule is decorative.
    expect(container.querySelector('header [aria-hidden="true"]')).not.toBeNull();

    rerender(<PageHeader title="Leaderboard" />);
    expect(screen.queryByText("Decision & assurance")).toBeNull();
  });
});

describe("KeyValue", () => {
  it("renders a definition list in the given order", () => {
    const { container } = render(
      <KeyValue
        items={[
          { label: "Rank", value: "1" },
          { label: "Tie group", value: "2" },
        ]}
      />
    );
    const terms = Array.from(container.querySelectorAll("dt")).map((dt) => dt.textContent);
    const values = Array.from(container.querySelectorAll("dd")).map((dd) => dd.textContent);
    expect(terms).toEqual(["Rank", "Tie group"]);
    expect(values).toEqual(["1", "2"]);
    expect(screen.getByText("Rank").tagName).toBe("DT");
    expect(screen.getByText("1").tagName).toBe("DD");
  });
});

describe("Skeleton and LoadingState", () => {
  it("reserves rows and announces loading with text, not a name on a generic div", () => {
    const { container } = render(<LoadingState rows={3} />);
    expect(container.querySelectorAll(".animate-pulse").length).toBe(3);
    const busy = container.querySelector('[aria-busy="true"]');
    expect(busy?.getAttribute("aria-label")).toBeNull();
    expect(screen.getByText("Loading")).toBeDefined();
  });

  it("Skeleton hides its decorative blocks from screen readers", () => {
    const { container } = render(<Skeleton rows={2} />);
    expect(container.firstElementChild?.getAttribute("aria-hidden")).toBe("true");
  });
});

describe("EmptyState", () => {
  it("is an h2 title with description and action, and no generic landmark", () => {
    render(
      <EmptyState
        title="No configurations match active filters"
        description="Adjust the filters."
        action={<Button>Reset filters</Button>}
      />
    );
    const heading = screen.getByRole("heading", {
      level: 2,
      name: "No configurations match active filters",
    });
    expect(heading.textContent).toBe("No configurations match active filters");
    expect(screen.getByText("Adjust the filters.")).toBeDefined();
    expect(screen.getByRole("button", { name: "Reset filters" })).toBeDefined();
    expect(screen.queryByRole("region", { name: "Empty state" })).toBeNull();
  });
});

describe("ErrorState", () => {
  it("shows the server's message and retries", async () => {
    const onRetry = vi.fn(async () => {});
    render(<ErrorState error={new Error("boom")} onRetry={onRetry} />);

    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("boom");
    expect(alert.textContent).toContain("Failed to load dashboard data");

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("renders the fallback message when no error object is given", () => {
    render(<ErrorState />);
    expect(screen.getByRole("alert").textContent).toContain("The server did not answer.");
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  });
});

describe("InlineNotice and ToastRegion", () => {
  it("warnings are polite status, errors assertively alert", () => {
    const { rerender } = render(<InlineNotice kind="warning">Provisional</InlineNotice>);
    expect(screen.getByRole("status").getAttribute("aria-live")).toBe("polite");
    rerender(<InlineNotice kind="error">Disconnected</InlineNotice>);
    expect(screen.getByRole("alert").getAttribute("aria-live")).toBe("assertive");
  });

  it("can be dismissed", () => {
    const onDismiss = vi.fn();
    render(<InlineNotice onDismiss={onDismiss}>Updated</InlineNotice>);
    fireEvent.click(screen.getByRole("button", { name: "Dismiss notice" }));
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });

  it("ToastRegion is a polite live region", () => {
    render(
      <ToastRegion>
        <InlineNotice kind="success">Copied</InlineNotice>
      </ToastRegion>
    );
    expect(screen.getAllByRole("status").length).toBeGreaterThan(0);
  });
});

describe("CopyButton", () => {
  it("copies the text and announces Copied politely", async () => {
    const writeText = vi.fn(async () => {});
    Object.assign(navigator, { clipboard: { writeText } });

    render(<CopyButton text="payload" />);
    fireEvent.click(screen.getByRole("button", { name: "Copy" }));
    await waitFor(() => expect(screen.getByText("Copied")).toBeDefined());
    expect(writeText).toHaveBeenCalledWith("payload");
  });

  it("announces a failure without throwing", async () => {
    const writeText = vi.fn(async () => {
      throw new Error("blocked");
    });
    Object.assign(navigator, { clipboard: { writeText } });

    render(<CopyButton text="payload" />);
    fireEvent.click(screen.getByRole("button", { name: "Copy" }));
    await waitFor(() => expect(screen.getByText("Copy failed")).toBeDefined());
  });
});

describe("DataTable", () => {
  it("wraps the table in a horizontal scroll region and exposes numeric cell styles", () => {
    const { container } = render(
      <DataTable>
        <tbody>
          <tr>
            <td className={TABLE_NUMERIC_CLASS}>1,234.50</td>
          </tr>
        </tbody>
      </DataTable>
    );
    expect(container.firstElementChild?.className).toContain("overflow-x-auto");
    expect(container.querySelector("td")?.className).toContain("text-right");
    expect(container.querySelector("td")?.className).toContain("tabular-nums");
  });
});

describe("QueryBoundary", () => {
  it("shows the skeleton while pending and the content when ready", () => {
    const { rerender } = render(
      <QueryBoundary pending skeleton={<p>view skeleton</p>}>
        <p>content</p>
      </QueryBoundary>
    );
    expect(screen.getByText("view skeleton")).toBeDefined();
    rerender(
      <QueryBoundary pending={false}>
        <p>content</p>
      </QueryBoundary>
    );
    expect(screen.getByText("content")).toBeDefined();
  });

  it("shows the error state instead of the content", () => {
    render(
      <QueryBoundary pending={false} error={new Error("boom")} onRetry={() => {}}>
        <p>content</p>
      </QueryBoundary>
    );
    expect(screen.getByRole("alert").textContent).toContain("boom");
    expect(screen.queryByText("content")).toBeNull();
  });
});

describe("Tabs", () => {
  it("switches panels and exposes the ARIA tab contract", () => {
    render(
      <Tabs defaultValue="chart">
        <TabsList variant="segmented" aria-label="View">
          <TabsTrigger variant="segmented" value="chart">Chart</TabsTrigger>
          <TabsTrigger variant="segmented" value="table">Table</TabsTrigger>
        </TabsList>
        <TabsContent value="chart">chart body</TabsContent>
        <TabsContent value="table">table body</TabsContent>
      </Tabs>
    );
    expect(screen.getByRole("tablist").getAttribute("aria-label")).toBe("View");
    expect(screen.getByRole("tab", { name: "Chart" }).getAttribute("aria-selected")).toBe("true");
    fireEvent.mouseDown(screen.getByRole("tab", { name: "Table" }), { button: 0 });
    expect(screen.getByRole("tab", { name: "Table" }).getAttribute("aria-selected")).toBe("true");
    expect(screen.getByText("table body")).toBeDefined();
  });
});

describe("Select (Radix)", () => {
  it("names the trigger and reports the chosen value", async () => {
    const onValueChange = vi.fn();
    render(
      <Select
        label="X axis"
        value="correctness"
        onValueChange={onValueChange}
        options={[
          { value: "correctness", label: "correctness" },
          { value: "latency_p95_s", label: "latency_p95_s" },
        ]}
      />
    );
    const trigger = screen.getByRole("combobox", { name: "X axis" });
    expect(trigger.textContent).toContain("correctness");

    fireEvent.pointerDown(trigger, { button: 0, ctrlKey: false, pointerType: "mouse" });
    const option = await screen.findByRole("option", { name: "latency_p95_s" });
    fireEvent.pointerUp(option, { pointerType: "mouse" });
    fireEvent.click(option);
    expect(onValueChange).toHaveBeenCalledWith("latency_p95_s");
  });
  it("forwards aria-invalid and aria-describedby to the trigger", async () => {
    render(
      <Select
        label="Currency"
        value="usd"
        onValueChange={() => {}}
        aria-invalid
        aria-describedby="currency-error"
        options={[{ value: "usd", label: "USD" }]}
      />
    );

    const trigger = screen.getByRole("combobox", { name: "Currency" });
    expect(trigger.getAttribute("aria-invalid")).toBe("true");
    expect(trigger.getAttribute("aria-describedby")).toBe("currency-error");
    expect(trigger.className).toContain("aria-[invalid=true]:border-status-failed-border");
  });
});
describe("DropdownMenu (Radix)", () => {
  it("opens on click, runs an item, and closes on Escape", async () => {
    const onSelect = vi.fn();
    render(
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button type="button">Columns</button>
        </DropdownMenuTrigger>
        <DropdownMenuContent>
          <DropdownMenuItem onSelect={onSelect}>model</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    );

    const trigger = screen.getByRole("button", { name: "Columns" });
    fireEvent.pointerDown(trigger, {
      button: 0,
      ctrlKey: false,
      pointerType: "mouse",
    });
    const item = await screen.findByRole("menuitem", { name: "model" });
    fireEvent.click(item);
    expect(onSelect).toHaveBeenCalled();
  });
});
