import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import React from "react";
import { DecisionBanner } from "./DecisionBanner";

describe("DecisionBanner", () => {
  it("renders outcome pill, title, description, and eyebrow", () => {
    render(
      <DecisionBanner
        outcome="UNDECIDED"
        eyebrow="Release decision"
        title="Keep DeepSeek V4.1 Flash with p1-terse / r1-minimal"
        description="Release assurance is not yet proven on held-out confirmation tasks."
      />
    );

    expect(screen.getByText("Release decision")).toBeDefined();
    expect(screen.getByText("UNDECIDED")).toBeDefined();
    expect(
      screen.getByRole("heading", {
        level: 2,
        name: "Keep DeepSeek V4.1 Flash with p1-terse / r1-minimal",
      })
    ).toBeDefined();
    expect(
      screen.getByText(/Release assurance is not yet proven/)
    ).toBeDefined();
  });

  it("supports met and failed outcomes with custom icon and eyebrow", () => {
    render(
      <div>
        <DecisionBanner
          outcome="met"
          title="Recommended setup passes all constraints"
          description="Ready for rollout."
          eyebrow="Rollout approved"
          icon={<span data-testid="custom-icon">icon</span>}
        />
        <DecisionBanner
          outcome="fails"
          title="Constraint violation detected"
          description="Blocking release."
        />
      </div>
    );

    expect(screen.getByText("Rollout approved")).toBeDefined();
    expect(screen.getByTestId("custom-icon")).toBeDefined();
    expect(screen.getByText("Recommended setup passes all constraints")).toBeDefined();
    expect(screen.getByText("Constraint violation detected")).toBeDefined();
  });

  it("handles exact API outcome enums RECOMMEND, SHIP, UNDECIDED, PROVISIONAL, REVIEW, NONE, BLOCK", () => {
    render(
      <div>
        <DecisionBanner outcome="RECOMMEND" title="T1" description="D1" data-testid="banner-recommend" />
        <DecisionBanner outcome="SHIP" title="T2" description="D2" data-testid="banner-ship" />
        <DecisionBanner outcome="UNDECIDED" title="T3" description="D3" data-testid="banner-undecided" />
        <DecisionBanner outcome="PROVISIONAL" title="T4" description="D4" data-testid="banner-provisional" />
        <DecisionBanner outcome="REVIEW" title="T5" description="D5" data-testid="banner-review" />
        <DecisionBanner outcome="NONE" title="T6" description="D6" data-testid="banner-none" />
        <DecisionBanner outcome="BLOCK" title="T7" description="D7" data-testid="banner-block" />
      </div>
    );

    const recommendBanner = screen.getByTestId("banner-recommend");
    expect(recommendBanner.className).toContain("bg-status-met-bg");

    const shipBanner = screen.getByTestId("banner-ship");
    expect(shipBanner.className).toContain("bg-status-met-bg");

    const undecidedBanner = screen.getByTestId("banner-undecided");
    expect(undecidedBanner.className).toContain("bg-status-provisional-bg");

    const provisionalBanner = screen.getByTestId("banner-provisional");
    expect(provisionalBanner.className).toContain("bg-status-provisional-bg");

    const reviewBanner = screen.getByTestId("banner-review");
    expect(reviewBanner.className).toContain("bg-status-provisional-bg");

    const noneBanner = screen.getByTestId("banner-none");
    expect(noneBanner.className).toContain("bg-status-failed-bg");

    const blockBanner = screen.getByTestId("banner-block");
    expect(blockBanner.className).toContain("bg-status-failed-bg");
  });
});
