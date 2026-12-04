import React from "react";
import { ApiError } from "../api/client";

export interface ErrorMessageProps {
  error?: unknown;
  className?: string;
}

export function ErrorMessage({ error, className }: ErrorMessageProps) {
  let message = "The server did not answer.";

  if (error instanceof ApiError && error.message) {
    message = error.message;
  } else if (error instanceof Error && error.message) {
    message = error.message;
  } else if (typeof error === "string" && error.trim().length > 0) {
    message = error;
  }

  return (
    <div
      role="alert"
      className={className ?? "rounded-md bg-status-failed-bg p-4 text-sm text-status-failed-text  "}
    >
      {message}
    </div>
  );
}
