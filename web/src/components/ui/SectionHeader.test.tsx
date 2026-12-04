import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import React from "react";
import { SectionHeader } from "./SectionHeader";

describe("SectionHeader", () => {
  it("renders eyebrow, title, count badge, and actions", () => {
    render(
      <SectionHeader
        eyebrow="Configuration evidence"
        title="Setup rankings"
        count="8"
        actions={<button type="button">Action</button>}
      />
    );

    expect(screen.getByText("Configuration evidence")).toBeDefined();
    expect(screen.getByRole("heading", { level: 2, name: /Setup rankings/ })).toBeDefined();
    expect(screen.getByText("8")).toBeDefined();
    expect(screen.getByRole("button", { name: "Action" })).toBeDefined();
  });

  it("supports level 3 heading", () => {
    render(<SectionHeader title="Subsection" level={3} />);
    expect(screen.getByRole("heading", { level: 3, name: "Subsection" })).toBeDefined();
  });

  it("supports level 1 heading and minimal props without eyebrow, count, or actions", () => {
    render(<SectionHeader title="Top Page Title" level={1} />);
    expect(screen.getByRole("heading", { level: 1, name: "Top Page Title" })).toBeDefined();
  });
});
