import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { ErrorMessage } from "./ErrorMessage";
import { ApiError } from "../api/client";

describe("ErrorMessage", () => {
  it("renders ApiError message with role='alert'", () => {
    const error = new ApiError("Failed to fetch results.", 500, "internal");
    render(<ErrorMessage error={error} />);

    const alert = screen.getByRole("alert");
    expect(alert).toBeDefined();
    expect(alert.textContent).toBe("Failed to fetch results.");
    expect(alert.textContent).not.toContain("stack");
  });

  it("renders fallback 'The server did not answer.' when error is undefined", () => {
    render(<ErrorMessage />);

    const alert = screen.getByRole("alert");
    expect(alert.textContent).toBe("The server did not answer.");
  });

  it("renders standard Error message", () => {
    render(<ErrorMessage error={new Error("Something broke")} />);

    const alert = screen.getByRole("alert");
    expect(alert.textContent).toBe("Something broke");
  });
});
