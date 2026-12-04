/** The honesty label over every value that comes from the race. */
export const WHAT_IF_LABEL =
  "search estimate (optimistic). Not confirmed on held-out scenarios: run fault-matrix run to confirm";

/**
 * The page never knows file paths, so the command keeps placeholders for the
 * matrix and the downloaded demand file.
 */
export const WHAT_IF_COMMAND =
  "fault-matrix run <your matrix.json> --demand <downloaded demand.json> --yes";
