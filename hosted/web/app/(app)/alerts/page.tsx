import Link from "next/link";
import { revalidatePath } from "next/cache";
import { api } from "@/lib/api";
import type { AlertRule, FiredAlert, Me, Project } from "@/lib/types";
import { Button, Card, Empty, Input, Notice, PageTitle, Select, Table, Td } from "@/components/ui";

async function createRule(form: FormData) {
  "use server";
  const body = {
    project_id: Number(form.get("project_id")),
    kind: String(form.get("kind")),
    threshold_pct: Number(form.get("threshold_pct") || 20),
    window_days: Number(form.get("window_days") || 7),
    email: String(form.get("email") || "") || null,
    slack_webhook_url: String(form.get("slack") || "") || null,
  };
  await api("/v1/alert-rules", { method: "POST", body: JSON.stringify(body) });
  revalidatePath("/alerts");
}

async function deleteRule(form: FormData) {
  "use server";
  await api(`/v1/alert-rules/${Number(form.get("id"))}`, { method: "DELETE" });
  revalidatePath("/alerts");
}

async function testRule(form: FormData) {
  "use server";
  await api(`/v1/alert-rules/${Number(form.get("id"))}/test`, { method: "POST" });
}

const KIND = { cost_share_rise: "Cost share rose", new_agent: "New, never-audited agent" } as const;

export default async function AlertsPage() {
  const me = await api<Me>("/v1/me");
  if (!me.plan.alerts) {
    return (
      <>
        <PageTitle>Alerts</PageTitle>
        <Notice>
          Alerts are part of Pro. <Link className="underline" href="/settings/billing">Upgrade</Link> to get an email or
          Slack message when an agent&apos;s cost share rises without an audit showing it helps.
        </Notice>
      </>
    );
  }
  const [rules, fired, projects] = await Promise.all([
    api<AlertRule[]>("/v1/alert-rules"),
    api<FiredAlert[]>("/v1/alerts"),
    api<Project[]>("/v1/projects"),
  ]);
  const admin = me.role !== "member";
  return (
    <>
      <PageTitle sub="Rules are checked every hour against trace data.">Alerts</PageTitle>
      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Rules" className="lg:col-span-2">
          {rules.length === 0 ? (
            <Empty>No rules yet.</Empty>
          ) : (
            <Table head={["When", "Threshold", "Window", "Notify", ""]}>
              {rules.map((r) => (
                <tr key={r.id}>
                  <Td>{KIND[r.kind]}</Td>
                  <Td>{r.kind === "cost_share_rise" ? `> ${r.threshold_pct}%` : "—"}</Td>
                  <Td>{r.window_days} days</Td>
                  <Td>{[r.email, r.slack_webhook_url && "Slack"].filter(Boolean).join(", ")}</Td>
                  <Td className="whitespace-nowrap text-right">
                    {admin && (
                      <span className="inline-flex gap-2">
                        <form action={testRule}>
                          <input type="hidden" name="id" value={r.id} />
                          <Button variant="secondary">Send test</Button>
                        </form>
                        <form action={deleteRule}>
                          <input type="hidden" name="id" value={r.id} />
                          <Button variant="danger">Delete</Button>
                        </form>
                      </span>
                    )}
                  </Td>
                </tr>
              ))}
            </Table>
          )}
        </Card>
        {admin && (
          <Card title="New rule">
            <form action={createRule} className="space-y-3">
              <Select label="Project" name="project_id" required>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.client_name ? `${p.client_name} · ${p.name}` : p.name}
                  </option>
                ))}
              </Select>
              <Select label="When" name="kind">
                <option value="cost_share_rise">An agent&apos;s cost share rises</option>
                <option value="new_agent">A new agent appears</option>
              </Select>
              <Input label="Rise threshold (%)" name="threshold_pct" type="number" defaultValue={20} min={1} />
              <Input label="Window (days)" name="window_days" type="number" defaultValue={7} min={1} max={90} />
              <Input label="Email" name="email" type="email" defaultValue={me.email} />
              <Input label="Slack webhook URL" name="slack" type="url" placeholder="https://hooks.slack.com/…" />
              <Button type="submit">Add rule</Button>
            </form>
          </Card>
        )}
      </div>
      <Card className="mt-6" title="Fired alerts">
        {fired.length === 0 ? (
          <Empty>Nothing has fired.</Empty>
        ) : (
          <Table head={["Day", "Agent", "Message", "Workflow"]}>
            {fired.map((a) => (
              <tr key={a.id}>
                <Td>{a.day}</Td>
                <Td className="font-medium">{a.agent_id}</Td>
                <Td>{a.message}</Td>
                <Td>
                  <Link className="text-brand hover:underline" href={`/workflows/${a.workflow_id}`}>
                    Open
                  </Link>
                </Td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </>
  );
}
