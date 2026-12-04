import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { Stack, stackText } from "./Stack";

describe("Stack component and stackText helper", () => {
  const factors = ["harness", "model", "prompt", "rules"];

  describe("stackText", () => {
    it("formats options in the given factor order", () => {
      const options = {
        rules: "v4",
        harness: "own",
        prompt: "p2",
        model: "m-local-b",
      };
      expect(stackText(options, factors)).toBe(
        "harness=own, model=m-local-b, prompt=p2, rules=v4"
      );
    });

    it("skips factors missing from options", () => {
      const options = {
        model: "m-local-b",
        rules: "v4",
      };
      expect(stackText(options, factors)).toBe("model=m-local-b, rules=v4");
    });

    it("returns 'unknown' for null or undefined options", () => {
      expect(stackText(null, factors)).toBe("unknown");
      expect(stackText(undefined, factors)).toBe("unknown");
    });

    it("returns 'unknown' when options is empty or contains none of the factors", () => {
      expect(stackText({}, factors)).toBe("unknown");
      expect(stackText({ other: "val" }, factors)).toBe("unknown");
    });
  });

  describe("Stack", () => {
    it("renders an inline description list, one factor: option pair per factor", () => {
      const options = {
        harness: "own",
        model: "m-local-b",
        prompt: "p2",
        rules: "v4",
      };
      const { container } = render(<Stack options={options} factors={factors} />);
      const dl = container.querySelector("dl");
      expect(dl).not.toBeNull();

      const dts = screen.getAllByRole("term");
      expect(dts.map((dt) => dt.textContent)).toEqual([
        "harness:",
        "model:",
        "prompt:",
        "rules:",
      ]);

      const dds = screen.getAllByRole("definition");
      expect(dds.map((dd) => dd.textContent)).toEqual([
        "own",
        "m-local-b",
        "p2",
        "v4",
      ]);
    });

    it("skips missing factors", () => {
      const options = {
        model: "m-local-b",
      };
      render(<Stack options={options} factors={factors} />);
      expect(screen.getByText("model:")).not.toBeNull();
      expect(screen.getByText("m-local-b")).not.toBeNull();
      expect(screen.queryByText("harness:")).toBeNull();
    });

    it("renders UnknownValue when options is null or undefined", () => {
      const { rerender } = render(<Stack options={null} factors={factors} />);
      expect(screen.getByText("unknown")).not.toBeNull();

      rerender(<Stack options={undefined} factors={factors} />);
      expect(screen.getByText("unknown")).not.toBeNull();
    });

    it("renders an option value containing HTML/XSS as plain text with no img element in DOM", () => {
      const xssValue = "<img src=x onerror=window.__xss=1>";
      const { container } = render(
        <Stack options={{ model: xssValue }} factors={["model"]} />
      );

      expect(container.querySelector("img")).toBeNull();
      expect(screen.getByText(xssValue)).not.toBeNull();
    });

    it("applies className to the dl element", () => {
      const { container } = render(
        <Stack options={{ model: "m1" }} factors={["model"]} className="my-custom-class" />
      );
      const dl = container.querySelector("dl");
      expect(dl?.className).toContain("my-custom-class");
    });
  });
});
