import React from "react";

export function SessionEnded() {
  return (
    <main className="min-h-screen flex items-center justify-center p-6 bg-canvas text-text-primary  ">
      <div className="max-w-md text-center space-y-4">
        <h1 className="text-2xl font-bold">Session ended</h1>
        <p>This dashboard session has ended. Open the URL printed by fault-matrix serve again.</p>
      </div>
    </main>
  );
}
