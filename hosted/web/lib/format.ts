export const pct = (v: number | null | undefined, digits = 1): string =>
  v === null || v === undefined ? "—" : `${v.toFixed(digits)}%`;

export const signed = (v: number | null | undefined, digits = 3): string =>
  v === null || v === undefined ? "—" : `${v >= 0 ? "+" : ""}${v.toFixed(digits)}`;

export const usd = (v: number | null | undefined): string =>
  v === null || v === undefined ? "—" : v < 0.01 ? `$${v.toFixed(4)}` : `$${v.toFixed(2)}`;

export const day = (iso: string): string => new Date(iso).toISOString().slice(0, 10);

export const VERDICT_LABEL: Record<string, string> = {
  improves: "Cut: improves",
  safe_to_cut: "Safe to cut",
  keep: "Keep",
  insufficient: "Not enough evidence",
  not_removable: "Not removable",
};

export const VERDICT_TONE: Record<string, "good" | "ok" | "bad" | "muted"> = {
  improves: "good",
  safe_to_cut: "ok",
  keep: "bad",
  insufficient: "muted",
  not_removable: "muted",
};
