export interface ClaimItem {
  text: string;
  source_ids: string[];
}

export interface PlanStep {
  id: string;
  title: string;
  status: "pending" | "in_progress" | "done" | "gap";
  note?: string;
}

export interface ReportSection {
  title: string;
  claims: ClaimItem[];
}

export interface AgentStepEvent {
  name: string;
  ms?: number;
  ids?: string[];
  count?: number;
  accepted?: number;
  rejected?: string[];
  repaired?: number;
  action?: string;
  prompt_tokens?: number;
  completion_tokens?: number;
  scores?: Record<string, number>;
  details?: Array<{
    id: string;
    score: number;
    bm25: number;
    vector: number;
    rrf: number;
    rerank: number;
    matched_concepts?: string[];
  }>;
  rewrite?: {
    entities?: string[];
    years?: number[];
    concepts?: string[];
    inferred_ratios?: Array<[string, string, string]>;
  };
  steps?: PlanStep[];
  query?: string;
  calc_id?: string;
  label?: string;
  status?: string;
  flagged_ids?: string[];
  scanned_docs?: number;
  code?: string;
  tool?: string;
  rejected_count?: number;
  reason?: string;
  before_rejected?: number;
  after_rejected?: number;
}

export interface MetricCalculation {
  kind?: "ratio" | "cross_compare";
  name: string;
  year?: number;
  entity?: string;
  previous?: number;
  current?: number;
  delta?: number;
  growth_pct?: string | null;
  unit?: string;
  // Ratio fields
  numerator_id?: string;
  denominator_id?: string;
  numerator_name?: string;
  denominator_name?: string;
  numerator_current?: number;
  denominator_current?: number;
  numerator_previous?: number;
  denominator_previous?: number;
  current_pct?: string;
  previous_pct?: string;
  pp_delta?: string;
  // Cross-compare fields
  source_id_a?: string;
  source_id_b?: string;
  entity_a?: string;
  entity_b?: string;
  metric_a?: { name: string; year: number; previous: number; current: number; delta: number; growth_pct: string | null };
  metric_b?: { name: string; year: number; previous: number; current: number; delta: number; growth_pct: string | null };
  current_diff?: number;
  multiple?: string | null;
  growth_diff_pp?: string | null;
  caveat?: string;
}

export interface ResearchChartsData {
  growth_comparison?: Array<{
    source_id: string;
    entity: string;
    name: string;
    year: number;
    previous: number;
    current: number;
    delta: number;
    growth_pct: number | null;
    unit?: string;
  }>;
  ratio_comparison?: Array<{
    id: string;
    source_id?: string;
    entity: string;
    year: number;
    label: string;
    previous_pct: number;
    current_pct: number;
    pp_delta: number;
  }>;
  entity_comparison?: Array<{
    id: string;
    label: string;
    source_id_a?: string;
    source_id_b?: string;
    entity_a: string;
    entity_b: string;
    value_a: number;
    value_b: number;
    growth_a: number | null;
    growth_b: number | null;
    multiple: number | null;
    unit?: string;
  }>;
}

export interface AgentRunData {
  version?: number;
  mode: "local" | "deepseek" | "abstain";
  reason?: string | null;
  claims: ClaimItem[];
  events: AgentStepEvent[];
  calculations: Record<string, MetricCalculation>;
  usage: { calls: number; prompt_tokens: number; completion_tokens: number };
  duration_ms: number;
  budget: number;
  model: string;
  read_ids: string[];
  executive_summary?: string;
  sections?: ReportSection[];
  risks?: ClaimItem[];
  information_gaps?: string[];
  plan?: PlanStep[];
  charts?: ResearchChartsData;
  cost_estimate_cny?: number;
  security?: {
    scanned_docs: number;
    flagged_ids: string[];
    alerts: Array<{ source_id: string; title: string; rules: string[]; snippets: string[] }>;
    status: "clean" | "quarantined";
  };
  repaired_count?: number;
}

export function shortSourceLabel(sourceId: string): string {
  const numeric = sourceId.match(/_(\d+)$/)?.[1];
  return numeric ? String(Number(numeric)) : sourceId;
}
