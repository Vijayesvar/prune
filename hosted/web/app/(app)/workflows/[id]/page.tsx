import Link from "next/link";
import { api } from "@/lib/api";
import { day, pct, signed, usd, VERDICT_LABEL, VERDICT_TONE } from "@/lib/format";
import type { WorkflowPage } from "@/lib/types";
import { CostShareChart, TimelineChart } from "@/components/charts";
import { Badge, Card, Empty, PageTitle, Table, Td } from "@/components/ui";

export default async function WorkflowDetail({ params }: { params: { id: string } }) {
  const wf = await api<WorkflowPage>(`/v1/workflows/${Number(params.id)}`);
  const timeline = wf.timeline.map((a) => ({
    date: day(a.created_at),
    cost_per_task: a.cost_per_task,
    quality_mean: a.quality_mean,
    saving: a.cost_saving_pct,
  }));
  const agents = Array.from(new Set(wf.cost_share.flatMap((d) => Object.keys(d).filter((k) => k !== "day"))));
  const latest = wf.timeline.at(-1);
  const previous = wf.timeline.at(-2);
  return (
    <>
      <PageTitle sub={latest ? `Last audit ${day(latest.created_at)} · ${wf.timeline.length} in history` : undefined}>
        {wf.name}
      </PageTitle>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Audit timeline">
          {timeline.length ? <TimelineChart data={timeline} /> : <Empty>No audits yet.</Empty>}
        </Card>
        <Card title="Live cost share" actions={<span className="text-xs text-gray-500">from traces, last 30 days</span>}>
          {wf.cost_share.length ? (
            <CostShareChart data={wf.cost_share} agents={agents} />
          ) : (
            <Empty>Send OpenTelemetry traces to see each agent&apos;s share of cost.</Empty>
          )}
        </Card>
      </div>
      <Card
        className="mt-6"
        title="Current verdicts"
        actions={
          latest && (
            <div className="flex gap-3 text-sm">
              <Link className="text-brand hover:underline" href={`/audits/${latest.id}`}>
                Latest audit
              </Link>
              {previous && (
                <Link className="text-brand hover:underline" href={`/diff?a=${previous.id}&b=${latest.id}`}>
                  Compare with previous
                </Link>
              )}
            </div>
          )
        }
      >
        {wf.verdicts.length === 0 ? (
          <Empty>No audit yet.</Empty>
        ) : (
          <Table head={["Agent", "Verdict", "Quality change", "Cost saving", "Cost share"]}>
            {wf.verdicts.map((v) => (
              <tr key={v.agent_id}>
                <Td className="font-medium">{v.agent_id}</Td>
                <Td>
                  <Badge tone={VERDICT_TONE[v.verdict] ?? "muted"}>{VERDICT_LABEL[v.verdict] ?? v.verdict}</Badge>
                </Td>
                <Td>{signed(v.quality_delta)}</Td>
                <Td>{pct(v.cost_saving_pct)}</Td>
                <Td>{pct(v.cost_share * 100)}</Td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
      <Card className="mt-6" title="History">
        <Table head={["Date", "Source", "Commit", "Removed", "Cost saving", "Quality change", "Spend"]}>
          {[...wf.timeline].reverse().map((a) => (
            <tr key={a.id}>
              <Td>
                <Link className="text-brand hover:underline" href={`/audits/${a.id}`}>
                  {day(a.created_at)}
                </Link>
              </Td>
              <Td>{a.source}</Td>
              <Td>{a.commit_sha ? <code>{a.commit_sha.slice(0, 7)}</code> : "—"}</Td>
              <Td>
                {a.agents_removed} of {a.n_agents}
              </Td>
              <Td>{pct(a.cost_saving_pct)}</Td>
              <Td>{signed(a.quality_change)}</Td>
              <Td>{usd(a.spend_usd)}</Td>
            </tr>
          ))}
        </Table>
      </Card>
    </>
  );
}
