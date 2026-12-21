// Genererad av `make api-types` från backendens OpenAPI-schema. Ändra inte för hand.
/* eslint-disable */

/** En referens att jämföra mot. */
export type Benchmark = {
  ticker: string;
  name: string;
  role: "bransch" | "marknad";
};

/** Förbrukning för en datakälla. */
export type BudgetOut = {
  source: string;
  hour_used: number;
  hour_budget: number;
  day_used: number;
  day_budget: number;
};

/** Ett kvalitetsfynd. */
export type FindingOut = {
  check: string;
  severity: string;
  ticker: string;
  message: string;
  days: string[];
  count: number;
};

export type HTTPValidationError = {
  detail?: ValidationError[];
};

/** Svar från hälsokontrollen. */
export type Health = {
  status: string;
  version: string;
};

/** Ett bolag i universumet. */
export type Member = {
  ticker: string;
  name: string;
  in_etfs: string[];
};

/** Dagspriser för en ticker, kolumnvis (effektivt för grafer). */
export type PriceSeries = {
  day: string[];
  open: (number | null)[];
  high: (number | null)[];
  low: (number | null)[];
  close: (number | null)[];
  volume: (number | null)[];
};

/** Priser för flera tickers ur en version. */
export type PricesOut = {
  snapshot: string;
  adjusted: boolean;
  series: Record<string, PriceSeries>;
  missing: string[];
};

/** Kvalitetsrapport för en version. */
export type QualityOut = {
  snapshot: string;
  status: string;
  rows: number;
  tickers: number;
  findings: FindingOut[];
};

/** En version i datasjön. */
export type SnapshotOut = {
  id: string;
  created_at: string;
  rows: number;
  tickers: string[];
  first_day: string | null;
  last_day: string | null;
  current: boolean;
  quality: string | null;
};

/** Varifrån medlemslistan kommer. */
export type Source = {
  etf: string;
  provider: string;
  url: string;
  as_of: string;
};

/** Översikt för terminalens statusrad. */
export type StatusOut = {
  sync: SyncStatusOut | null;
  current: SnapshotOut | null;
  budget: BudgetOut[];
};

/** Senaste synken. */
export type SyncStatusOut = {
  started_at: string;
  finished_at: string;
  mode: string;
  universe: string;
  message: string;
  quality: string;
  new_rows: number;
  approved: boolean;
  snapshot: string | null;
  resumed?: string | null;
  failures: Record<string, string>;
  stopped_reason: string;
};

/** Ett validerat universum. */
export type Universe = {
  name: string;
  description: string;
  currency: "USD";
  calendar: "XNYS";
  sources: Source[];
  members: Member[];
  benchmarks?: Benchmark[];
};

export type ValidationError = {
  loc: (string | number)[];
  msg: string;
  type: string;
  input?: unknown;
  ctx?: Record<string, unknown>;
};
