export type Plan = {
  name: string;
  price_usd_month: number | null;
  max_workflows: number | null;
  history_days: number | null;
  alerts: boolean;
  ci_comments: boolean;
  pdf: boolean;
  branded_pdf: boolean;
  client_workspaces: boolean;
};

export type Me = {
  email: string;
  name: string | null;
  org_id: number;
  role: "owner" | "admin" | "member";
  plan: Plan;
  orgs: { id: number; name: string; role: string }[];
};

export type AuditSummary = {
  id: number;
  workflow_id: number;
  created_at: string;
  source: string;
  commit_sha: string | null;
  quality_mean: number;
  cost_per_task: number;
  cost_saving_pct: number;
  quality_change: number;
  agents_removed: number;
  n_agents: number;
  spend_usd: number;
  prune_version: string;
};

export type WorkflowListItem = { id: number; name: string; project_id: number; latest: AuditSummary | null };

export type Verdict = {
  agent_id: string;
  verdict: string;
  quality_delta: number | null;
  cost_saving_pct: number | null;
  cost_share: number;
};

export type WorkflowPage = {
  id: number;
  name: string;
  project_id: number;
  timeline: AuditSummary[];
  verdicts: Verdict[];
  cost_share: ({ day: string } & Record<string, number | string>)[];
};

export type Project = { id: number; name: string; client_name: string | null };
export type ApiKey = {
  id: number;
  name: string;
  prefix: string;
  project_id: number;
  scopes: string[];
  created_at: string;
  last_used_at: string | null;
  revoked: boolean;
  key?: string;
};
export type Member = { id: number; email: string; name: string | null; role: string };
export type AlertRule = {
  id: number;
  project_id: number;
  kind: "cost_share_rise" | "new_agent";
  threshold_pct: number;
  window_days: number;
  email: string | null;
  slack_webhook_url: string | null;
  enabled: boolean;
};
export type FiredAlert = {
  id: number;
  workflow_id: number;
  kind: string;
  agent_id: string;
  message: string;
  day: string;
  delivered: Record<string, boolean>;
  created_at: string;
};
export type Brand = {
  agency_name?: string | null;
  client_name?: string | null;
  primary_color?: string | null;
  logo_data_uri?: string | null;
};
