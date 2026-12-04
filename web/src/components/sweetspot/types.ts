// One definition only: the shared interface in src/lib/sweetspot.ts (SPEC.md).
export type {
  Money,
  Limits,
  SetupIn,
  FactMust,
  FactValue,
  Inputs,
  SetupOut,
  SweetSpotResult,
} from "../../lib/sweetspot";

export interface PolicyFilters {
  usUpstreamOnly: boolean;
  openLicenceOnly: boolean;
  requireProvenMusts: boolean;
}
