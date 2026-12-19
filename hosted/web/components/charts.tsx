"use client";

import {
  Area,
  AreaChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

const PALETTE = ["#2f6f4f", "#3b82f6", "#d97706", "#9333ea", "#dc2626", "#0891b2", "#65a30d", "#db2777"];

export type TimelinePoint = { date: string; cost_per_task: number; quality_mean: number; saving: number };

/** Audit history: cost per task and quality over time. */
export function TimelineChart({ data }: { data: TimelinePoint[] }) {
  return (
    <div className="h-64" role="img" aria-label="Cost per task and quality across audits">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="#eee" />
          <XAxis dataKey="date" fontSize={12} />
          <YAxis yAxisId="cost" fontSize={12} tickFormatter={(v: number) => `$${v.toFixed(3)}`} />
          <YAxis yAxisId="q" orientation="right" domain={[0, 1]} fontSize={12} />
          <Tooltip />
          <Legend />
          <Line yAxisId="cost" type="monotone" dataKey="cost_per_task" name="Cost per task" stroke={PALETTE[0]} dot isAnimationActive={false} />
          <Line yAxisId="q" type="monotone" dataKey="quality_mean" name="Quality" stroke={PALETTE[1]} dot isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

/** Live cost share per agent from traces (stacked, 0..1). */
export function CostShareChart({ data, agents }: { data: Record<string, number | string>[]; agents: string[] }) {
  return (
    <div className="h-64" role="img" aria-label="Share of cost per agent by day">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} stackOffset="expand" margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="#eee" />
          <XAxis dataKey="day" fontSize={12} />
          <YAxis tickFormatter={(v: number) => `${Math.round(v * 100)}%`} fontSize={12} />
          <Tooltip formatter={(v: number) => `${(v * 100).toFixed(1)}%`} />
          <Legend />
          {agents.map((a, i) => (
            <Area key={a} type="monotone" dataKey={a} stackId="1" stroke={PALETTE[i % PALETTE.length]}
              fill={PALETTE[i % PALETTE.length]} fillOpacity={0.6} isAnimationActive={false} />
          ))}
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
