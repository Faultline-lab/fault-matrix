import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { Pager } from "./Pager";

describe("Pager component", () => {
  it("renders 'No rows' and disabled buttons when total is 0", () => {
    const onOffsetChange = vi.fn();
    render(
      <Pager
        total={0}
        offset={0}
        limit={50}
        onOffsetChange={onOffsetChange}
        label="Test pagination"
      />
    );

    expect(screen.getByText("No rows")).toBeDefined();
    const prevBtn = screen.getByRole("button", { name: "Previous" });
    const nextBtn = screen.getByRole("button", { name: "Next" });

    expect(prevBtn.hasAttribute("disabled")).toBe(true);
    expect(nextBtn.hasAttribute("disabled")).toBe(true);

    fireEvent.click(prevBtn);
    fireEvent.click(nextBtn);
    expect(onOffsetChange).not.toHaveBeenCalled();
  });

  it("renders page index range with formatCount when on the first page", () => {
    const onOffsetChange = vi.fn();
    render(
      <Pager
        total={92}
        offset={0}
        limit={50}
        onOffsetChange={onOffsetChange}
        label="Runs"
      />
    );

    expect(screen.getByText("Rows 1 to 50 of 92")).toBeDefined();
    const prevBtn = screen.getByRole("button", { name: "Previous" });
    const nextBtn = screen.getByRole("button", { name: "Next" });

    expect(prevBtn.hasAttribute("disabled")).toBe(true);
    expect(nextBtn.hasAttribute("disabled")).toBe(false);

    fireEvent.click(nextBtn);
    expect(onOffsetChange).toHaveBeenCalledTimes(1);
    expect(onOffsetChange).toHaveBeenCalledWith(50);
  });

  it("renders second page and disables Next button when at the end", () => {
    const onOffsetChange = vi.fn();
    render(
      <Pager
        total={92}
        offset={50}
        limit={50}
        onOffsetChange={onOffsetChange}
      />
    );

    expect(screen.getByText("Rows 51 to 92 of 92")).toBeDefined();
    const prevBtn = screen.getByRole("button", { name: "Previous" });
    const nextBtn = screen.getByRole("button", { name: "Next" });

    expect(prevBtn.hasAttribute("disabled")).toBe(false);
    expect(nextBtn.hasAttribute("disabled")).toBe(true);

    fireEvent.click(prevBtn);
    expect(onOffsetChange).toHaveBeenCalledTimes(1);
    expect(onOffsetChange).toHaveBeenCalledWith(0);
  });

  it("formats large numbers using formatCount", () => {
    render(
      <Pager
        total={12500}
        offset={1000}
        limit={100}
        onOffsetChange={vi.fn()}
      />
    );

    expect(screen.getByText("Rows 1,001 to 1,100 of 12,500")).toBeDefined();
  });

  it("applies accessible label to the nav container", () => {
    render(
      <Pager
        total={10}
        offset={0}
        limit={5}
        onOffsetChange={vi.fn()}
        label="Custom search pagination"
      />
    );

    const nav = screen.getByRole("navigation", { name: "Custom search pagination" });
    expect(nav).toBeDefined();
  });

  it("clamps out-of-range offset so start never exceeds total", () => {
    const onOffsetChange = vi.fn();
    render(
      <Pager
        total={25}
        offset={999}
        limit={20}
        onOffsetChange={onOffsetChange}
      />
    );

    expect(screen.queryByText(/1,000/)).toBeNull();
    expect(screen.getByText("Rows 21 to 25 of 25")).toBeDefined();
    const prevBtn = screen.getByRole("button", { name: "Previous" });
    const nextBtn = screen.getByRole("button", { name: "Next" });
    expect(prevBtn.hasAttribute("disabled")).toBe(false);
    expect(nextBtn.hasAttribute("disabled")).toBe(true);

    fireEvent.click(prevBtn);
    expect(onOffsetChange).toHaveBeenCalledWith(0);
  });
});
