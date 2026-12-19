import Link from "next/link";
import { api } from "@/lib/api";
import { day, pct, usd } from "@/lib/format";
import type { WorkflowListItem } from "@/lib/types";
import { Card, Empty, PageTitle, Table, Td } from "@/components/ui";

export default async function WorkflowsPage() {
  const workflows = await api<WorkflowListItem[]>("/v1/workflows");
  return (
    <>
      <PageTitle sub="Each workflow is created the first time an audit or trace arrives for it.">Workflows</PageTitle>
      <Card>
        {workflows.length === 0 ? (
          <Empty>
            No workflows yet. <Link className="text-brand underline" href="/onboarding">Send your first audit</Link>.
          </Empty>
        ) : (
          <Table head={["Workflow", "Last audit", "Agents", "Cut", "Cost saving", "Cost per task"]}>
            {workflows.map((w) => (
              <tr key={w.id}>
                <Td>
                  <Link href={`/workflows/${w.id}`} className="font-medium text-brand hover:underline">
                    {w.name}
                  </Link>
                </Td>
                <Td>{w.latest ? day(w.latest.created_at) : "—"}</Td>
                <Td>{w.latest?.n_agents ?? "—"}</Td>
                <Td>{w.latest?.agents_removed ?? "—"}</Td>
                <Td>{pct(w.latest?.cost_saving_pct)}</Td>
                <Td>{usd(w.latest?.cost_per_task)}</Td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </>
  );
}
