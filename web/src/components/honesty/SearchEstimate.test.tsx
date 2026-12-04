import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { SearchEstimate } from "./SearchEstimate";
import { SEARCH_ESTIMATE } from "../../lib/format";

describe("SearchEstimate", () => {
  it("enforces Product Rule b: carries exactly the text 'search estimate (optimistic)'", () => {
    render(<SearchEstimate />);
    expect(screen.getByText("search estimate (optimistic)")).toBeDefined();
    expect(screen.getByText(SEARCH_ESTIMATE)).toBeDefined();
  });

  it("appends optional detail prop after a colon", () => {
    render(<SearchEstimate detail="from the first race round only" />);
    expect(
      screen.getByText("search estimate (optimistic): from the first race round only")
    ).toBeDefined();
  });

  it("handles detail prop that already begins with a colon", () => {
    render(<SearchEstimate detail=": from the first race round only" />);
    expect(
      screen.getByText("search estimate (optimistic): from the first race round only")
    ).toBeDefined();
  });
});
