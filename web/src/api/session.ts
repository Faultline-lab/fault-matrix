import { useSyncExternalStore } from "react";

let sessionEnded = false;
const listeners = new Set<() => void>();

function emitChange(): void {
  for (const listener of listeners) {
    listener();
  }
}

export function markSessionEnded(): void {
  if (!sessionEnded) {
    sessionEnded = true;
    emitChange();
  }
}

export function resetSessionForTests(): void {
  sessionEnded = false;
  emitChange();
}

function subscribe(callback: () => void): () => void {
  listeners.add(callback);
  return () => {
    listeners.delete(callback);
  };
}

function getSnapshot(): boolean {
  return sessionEnded;
}

export function useSessionEnded(): boolean {
  return useSyncExternalStore(subscribe, getSnapshot, () => false);
}
