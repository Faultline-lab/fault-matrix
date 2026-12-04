import React, { useMemo } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "react-router";
import { router } from "./app/router";
import { createQueryClient } from "./api/queries";
import { useSessionEnded } from "./api/session";
import { SessionEnded } from "./app/SessionEnded";

export interface AppProps {
  client?: QueryClient;
}

export function AppContent() {
  const sessionEnded = useSessionEnded();

  return (
    <>
      {sessionEnded ? <SessionEnded /> : <RouterProvider router={router} />}
    </>
  );
}

export function App({ client }: AppProps = {}) {
  const queryClient = useMemo(() => client ?? createQueryClient(), [client]);

  return (
    <QueryClientProvider client={queryClient}>
      <AppContent />
    </QueryClientProvider>
  );
}
