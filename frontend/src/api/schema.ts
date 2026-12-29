// Genererad av `make api-types` från backendens OpenAPI-schema. Ändra inte för hand.
/* eslint-disable */

/** En referens att jämföra mot. */
export type Benchmark = {
  ticker: string;
  name: string;
  role: "bransch" | "marknad";
};

/** Referensens kapitalkurva en dag, köpt till samma stängning som portföljen. */
export type BenchmarkPointOut = {
  day: string;
  equity: number;
};

/** Förbrukning för en datakälla. */
export type BudgetOut = {
  source: string;
  hour_used: number;
  hour_budget: number;
  day_used: number;
  day_budget: number;
};

/** Bidrag från en ticker till bruttoavkastningen över hela perioden. */
export type Contribution = {
  ticker: string;
  contribution: number;
  average_weight: number;
  days_held: number;
};

/** En period under tidigare topp: från toppen via botten till återhämtningen. */
export type DrawdownPeriod = {
  peak: string;
  trough: string;
  recovery: string | null;
  depth: number;
  days_to_trough: number;
  days_to_recovery: number | null;
  days: number;
};

/** Inställningar för jämförelsen mellan motorerna. */
export type EngineCheckRequest = {
  /** Startkapital i USD för NautilusTrader */
  capital?: number | null;
};

/** Jämförelsen och om den håller sig inom gränserna. */
export type EngineComparison = {
  run_id: string;
  base: EngineSide;
  other: EngineSide;
  days: number;
  correlation: number | null;
  max_equity_difference: number;
  cagr_difference: number | null;
  cost_difference: number | null;
  capital: number | null;
  nautilus_version: string | null;
  ok: boolean;
  problems?: string[];
  causes?: string[];
  warnings?: string[];
};

/** Motorinställningar för en körning. */
export type EngineConfigOut = {
  delay_days: number;
  commission_bps: number;
  slippage_bps: number;
  max_gross: number;
  allow_short: boolean;
};

/** Utfallet i en motor. */
export type EngineSide = {
  engine: string;
  total_return: number;
  cagr: number | null;
  sharpe: number | null;
  costs: number;
  turnover: number;
};

/** En dag på kapitalkurvan. */
export type EquityPointOut = {
  day: string;
  equity: number;
  drawdown: number;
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

/** Ett innehav vid periodens slut. */
export type HoldingOut = {
  ticker: string;
  weight: number;
};

/** En titt på testperioden. */
export type HoldoutLookOut = {
  created_at: string;
  strategy: string;
  params: Record<string, number | boolean | string>;
  code_hash: string;
  run_id: string;
  snapshot: string;
};

/** Den avskilda testperioden och tittarna på den. */
export type HoldoutOut = {
  /** Testperiodens första dag. Null om ingen är satt. */
  start: string | null;
  last_development_day: string | null;
  looks: HoldoutLookOut[];
  looks_by_strategy: Record<string, number>;
  warnings: string[];
};

/** Ett bolag i universumet. */
export type Member = {
  ticker: string;
  name: string;
  in_etfs: string[];
};

/** Nyckeltal. Odefinierade värden är null och förklaras i notes. */
export type MetricsOut = {
  days: number;
  start: string | null;
  end: string | null;
  total_return: number;
  cagr: number | null;
  volatility: number | null;
  sharpe: number | null;
  sortino: number | null;
  max_drawdown: number;
  max_drawdown_days: number;
  calmar: number | null;
  turnover_per_year: number | null;
  costs_per_year: number | null;
  win_rate: number | null;
  benchmark: string | null;
  beta: number | null;
  alpha: number | null;
  tracking_error: number | null;
  information_ratio: number | null;
  notes: string[];
};

/** En parameter för en strategi. */
export type ParamOut = {
  name: string;
  type: string;
  default: number | boolean | string;
  description: string;
  minimum: number | null;
  maximum: number | null;
  choices: string[];
};

/** Avkastning för en månad eller ett år. `month` är None för hela år. */
export type PeriodReturn = {
  year: number;
  month: number | null;
  strategy: number;
  benchmark: number | null;
  days: number;
};

/** Ett sammanhängande innehav i en ticker. */
export type Position = {
  ticker: string;
  side: string;
  entry: string;
  exit: string | null;
  days: number;
  average_weight: number;
  price_return: number | null;
  contribution: number;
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

/** En rad i bevakningslistan. Avkastningar som andelar (0,1 = 10 %), null om historik saknas. */
export type QuoteOut = {
  ticker: string;
  name: string;
  group: string;
  last_day: string;
  last: number;
  change_1d: number | null;
  ret_1m: number | null;
  ret_3m: number | null;
  ret_1y: number | null;
  ret_ytd: number | null;
  high_52w: number | null;
  low_52w: number | null;
  from_high_52w: number | null;
  volume_20d: number | null;
  stale: boolean;
};

/** Bevakningslistan för ett universum, ur en version av datasjön. */
export type QuotesOut = {
  snapshot: string;
  universe: string;
  as_of: string | null;
  quotes: QuoteOut[];
  missing: string[];
};

/** En dag med handel. */
export type Rebalance = {
  day: string;
  trades: number;
  turnover: number;
  cost: number;
};

/** Hela rapporten. `to_dict` ger en form som går att skicka som JSON. */
export type Report = {
  start: string | null;
  end: string | null;
  benchmark: string | null;
  gross_return: number;
  net_return: number;
  cost_drag: number;
  monthly: PeriodReturn[];
  yearly: PeriodReturn[];
  rolling: RollingPoint[];
  drawdowns: DrawdownPeriod[];
  contributions: Contribution[];
  positions: Position[];
  rebalances: Rebalance[];
  trades: Trade[];
  notes?: string[];
  significance?: SharpeSignificance | null;
};

/** Rullande mått en dag. None där fönstret inte är fullt. */
export type RollingPoint = {
  day: string;
  sharpe_6m: number | null;
  sharpe_12m: number | null;
  volatility_6m: number | null;
  volatility_12m: number | null;
  beta_6m: number | null;
  beta_12m: number | null;
};

/** En körning med inställningar, nyckeltal, kapitalkurva och slutinnehav. */
export type RunDetailOut = {
  id: string;
  created_at: string;
  status: string;
  strategy: string;
  params: Record<string, number | boolean | string>;
  universe: string;
  snapshot: string;
  sharpe: number | null;
  cagr: number | null;
  total_return: number | null;
  max_drawdown: number | null;
  error: string | null;
  finished_at: string | null;
  start: string | null;
  end: string | null;
  /** Signalerna fick använda data före start */
  warmup: boolean;
  /** Körningen använde den avskilda testperioden */
  holdout: boolean;
  /** vectorized eller nautilus */
  engine: string;
  /** Startkapital i USD (bara NautilusTrader) */
  capital: number | null;
  benchmark: string | null;
  engine_config: EngineConfigOut;
  git_commit: string | null;
  code_hash: string;
  engine_hash: string;
  metrics: MetricsOut | null;
  warnings: string[];
  equity: EquityPointOut[];
  /** Referensen (t.ex. SMH) på samma dagar, startar på 1,0. Tom om den saknas. */
  benchmark_equity: BenchmarkPointOut[];
  holdings: HoldingOut[];
  trades: number;
  /** PSR, deflated Sharpe och minsta mätperiod, med alla prövade varianter */
  significance?: SharpeSignificance | null;
  /** Senaste jämförelsen med den andra motorn, om den har gjorts */
  engine_check?: EngineComparison | null;
};

/** En backtest att köra. Allt utom strategin har standardvärden enligt ADR-0004. */
export type RunRequest = {
  strategy: string;
  params?: Record<string, number | boolean | string>;
  universe?: string;
  snapshot?: string | null;
  /** Första handelsdag. Äldre data används för signalerna. */
  start?: string | null;
  end?: string | null;
  delay_days?: number;
  commission_bps?: number;
  slippage_bps?: number;
  max_gross?: number;
  allow_short?: boolean;
  benchmark?: string | null;
  /** Ta med den avskilda testperioden. Registreras som en titt. */
  holdout?: boolean;
  /** Motor: den vektoriserade eller NautilusTrader */
  engine?: "vectorized" | "nautilus";
  /** Startkapital i USD för NautilusTrader */
  capital?: number | null;
};

/** En körning i listan. */
export type RunSummaryOut = {
  id: string;
  created_at: string;
  status: string;
  strategy: string;
  params: Record<string, number | boolean | string>;
  universe: string;
  snapshot: string;
  sharpe: number | null;
  cagr: number | null;
  total_return: number | null;
  max_drawdown: number | null;
  error: string | null;
};

/** Hur säker körningens Sharpe är, i ord och siffror. */
export type SharpeSignificance = {
  observations: number;
  sharpe: number;
  skewness: number;
  kurtosis: number;
  psr: number;
  trials: number;
  trial_sharpe_std: number | null;
  expected_max_sharpe: number;
  dsr: number;
  min_track_record_days: number | null;
  min_track_record_years: number | null;
  verdict: string;
  notes?: string[];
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

/** En strategi som kan köras. */
export type StrategyOut = {
  name: string;
  description: string;
  allow_short: boolean;
  params: ParamOut[];
};

/** Källkoden för en strategi, så att man ser exakt vad som körs. */
export type StrategySourceOut = {
  name: string;
  module: string;
  path: string;
  code_hash: string;
  source: string;
};

/** Ett sparat svep med hela resultattabellen. */
export type SweepDetailOut = {
  id: string;
  created_at: string;
  strategy: string;
  snapshot: string;
  variants: number;
  failed: number;
  seconds: number;
  workers: number;
  variants_tested_total: number;
  best: Record<string, unknown> | null;
  warnings: string[];
  grid: Record<string, unknown>;
  engine_config: Record<string, unknown>;
  start: string | null;
  end: string | null;
  rows: SweepRowOut[];
};

/** Ett svep som körs eller har körts. */
export type SweepJobOut = {
  id: string;
  strategy: string;
  status: string;
  done: number;
  total: number;
  started_at: string;
  finished_at: string | null;
  sweep_id: string | null;
  error: string | null;
};

/** Ett svep: rutnät av parametrar plus fasta parametrar och motorinställningar. */
export type SweepRequest = {
  strategy: string;
  grid: Record<string, (number | boolean | string)[]>;
  params?: Record<string, number | boolean | string>;
  universe?: string;
  snapshot?: string | null;
  start?: string | null;
  end?: string | null;
  delay_days?: number;
  commission_bps?: number;
  slippage_bps?: number;
  max_gross?: number;
  allow_short?: boolean;
  benchmark?: string | null;
  workers?: number | null;
};

/** En variant i resultattabellen. Odefinierade nyckeltal är null. */
export type SweepRowOut = {
  variant: number;
  params: Record<string, number | boolean | string>;
  metrics: Record<string, number | null>;
  error: string | null;
};

/** Ett sparat svep. */
export type SweepSummaryOut = {
  id: string;
  created_at: string;
  strategy: string;
  snapshot: string;
  variants: number;
  failed: number;
  seconds: number;
  workers: number;
  variants_tested_total: number;
  best: Record<string, unknown> | null;
  warnings: string[];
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

/** En ändrad vikt i en ticker. */
export type Trade = {
  day: string;
  ticker: string;
  from_weight: number;
  to_weight: number;
  traded: number;
  cost: number;
  price: number | null;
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

/** En walk-forward med fönster, nyckeltal och kurva. */
export type WalkForwardDetailOut = {
  id: string;
  created_at: string;
  strategy: string;
  snapshot: string;
  windows: number;
  train_months: number;
  test_months: number;
  anchored: boolean;
  select_by: string;
  sharpe: number | null;
  cagr: number | null;
  efficiency: number | null;
  distinct_params: number;
  warnings: string[];
  grid: Record<string, (number | boolean | string)[]>;
  universe: string;
  start: string | null;
  end: string | null;
  benchmark: string | null;
  train_sharpe_mean: number | null;
  metrics: MetricsOut;
  window_results: WindowOut[];
  equity: WalkForwardPointOut[];
  benchmark_equity: BenchmarkPointOut[];
  seconds: number;
  workers: number;
  variants_tested_total: number;
  code_hash: string;
  engine_hash: string;
  git_commit: string | null;
};

/** En walk-forward som körs eller har körts. */
export type WalkForwardJobOut = {
  id: string;
  strategy: string;
  status: string;
  done: number;
  total: number;
  started_at: string;
  finished_at: string | null;
  walkforward_id: string | null;
  error: string | null;
};

/** En dag på kurvan utanför urvalet. */
export type WalkForwardPointOut = {
  day: string;
  equity: number;
  drawdown: number;
  window: number;
};

/** Ett rutnät som i svepen, plus fönstren. */
export type WalkForwardRequest = {
  strategy: string;
  grid: Record<string, (number | boolean | string)[]>;
  params?: Record<string, number | boolean | string>;
  universe?: string;
  snapshot?: string | null;
  start?: string | null;
  end?: string | null;
  delay_days?: number;
  commission_bps?: number;
  slippage_bps?: number;
  max_gross?: number;
  allow_short?: boolean;
  benchmark?: string | null;
  workers?: number | null;
  train_months?: number;
  test_months?: number;
  /** Växande träning från start */
  anchored?: boolean;
  /** Ett av sharpe, sortino, cagr, calmar, total_return, max_drawdown */
  select_by?: string;
};

/** En walk-forward i listan. */
export type WalkForwardSummaryOut = {
  id: string;
  created_at: string;
  strategy: string;
  snapshot: string;
  windows: number;
  train_months: number;
  test_months: number;
  anchored: boolean;
  select_by: string;
  sharpe: number | null;
  cagr: number | null;
  efficiency: number | null;
  distinct_params: number;
  warnings: string[];
};

/** Ett fönster: träning, test, vald variant och utfall. */
export type WindowOut = {
  index: number;
  train_start: string;
  train_end: string;
  test_start: string;
  test_end: string;
  params: Record<string, number | boolean | string>;
  variants: number;
  failed: number;
  train_sharpe: number | null;
  train_cagr: number | null;
  test_sharpe: number | null;
  test_total_return: number | null;
  test_max_drawdown: number | null;
  test_days: number;
};
