import React from "react";
import { Link } from "react-router";
import { useTitle } from "../lib/useTitle";

export function NotFoundView() {
  useTitle("Not found");

  return (
    <div>
      <h1 className="text-xl font-semibold mb-2">Not found</h1>
      <p className="text-text-secondary  mb-4">This address is not part of the dashboard.</p>
      <Link
        to="/"
        className="inline-flex items-center text-sm font-medium text-accent hover:underline "
      >
        Home
      </Link>
    </div>
  );
}
