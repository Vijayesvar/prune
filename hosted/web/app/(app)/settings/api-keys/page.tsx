import { revalidatePath } from "next/cache";
import { cookies } from "next/headers";
import { api } from "@/lib/api";
import { day } from "@/lib/format";
import type { ApiKey, Me, Project } from "@/lib/types";
import { Button, Card, Empty, Input, Notice, PageTitle, Select, Table, Td } from "@/components/ui";

async function createKey(form: FormData) {
  "use server";
  const scopes = ["audits:write", "otlp:write"].filter((s) => form.get(s) === "on");
  const key = await api<ApiKey>("/v1/api-keys", {
    method: "POST",
    body: JSON.stringify({ name: String(form.get("name") || "default"), project_id: Number(form.get("project_id")), scopes }),
  });
  // Shown once on the next render, then gone.
  cookies().set("prune_new_key", key.key ?? "", { httpOnly: true, sameSite: "strict", maxAge: 60, path: "/settings" });
  revalidatePath("/settings/api-keys");
}

async function createProject(form: FormData) {
  "use server";
  const client = String(form.get("client_name") || "");
  await api("/v1/projects", {
    method: "POST",
    body: JSON.stringify({ name: String(form.get("name")), client_name: client || null }),
  });
  revalidatePath("/settings/api-keys");
}

async function revoke(form: FormData) {
  "use server";
  await api(`/v1/api-keys/${Number(form.get("id"))}`, { method: "DELETE" });
  revalidatePath("/settings/api-keys");
}

export default async function ApiKeysPage() {
  const [me, keys, projects] = await Promise.all([
    api<Me>("/v1/me"),
    api<ApiKey[]>("/v1/api-keys"),
    api<Project[]>("/v1/projects"),
  ]);
  const fresh = cookies().get("prune_new_key")?.value;
  const admin = me.role !== "member";
  const projectName = (id: number) => projects.find((p) => p.id === id)?.name ?? id;
  return (
    <>
      <PageTitle sub="Keys are stored hashed. Only the prefix is shown after creation.">API keys</PageTitle>
      {fresh && (
        <div className="mb-6">
          <Notice>
            Copy this key now. It will not be shown again: <code className="select-all">{fresh}</code>
          </Notice>
        </div>
      )}
      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Keys" className="lg:col-span-2">
          {keys.length === 0 ? (
            <Empty>No keys yet.</Empty>
          ) : (
            <Table head={["Name", "Prefix", "Project", "Scopes", "Last used", ""]}>
              {keys.map((k) => (
                <tr key={k.id} className={k.revoked ? "text-gray-400" : undefined}>
                  <Td>{k.name}</Td>
                  <Td>
                    <code>{k.prefix}…</code>
                  </Td>
                  <Td>{projectName(k.project_id)}</Td>
                  <Td>{k.scopes.join(", ")}</Td>
                  <Td>{k.last_used_at ? day(k.last_used_at) : "never"}</Td>
                  <Td className="text-right">
                    {k.revoked ? (
                      "revoked"
                    ) : (
                      admin && (
                        <form action={revoke}>
                          <input type="hidden" name="id" value={k.id} />
                          <Button variant="danger">Revoke</Button>
                        </form>
                      )
                    )}
                  </Td>
                </tr>
              ))}
            </Table>
          )}
        </Card>
        {admin && (
          <div className="space-y-6">
            <Card title="New key">
              {projects.length === 0 ? (
                <Empty>Create a project first.</Empty>
              ) : (
                <form action={createKey} className="space-y-3">
                  <Input label="Name" name="name" defaultValue="ci" />
                  <Select label="Project" name="project_id">
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.client_name ? `${p.client_name} · ${p.name}` : p.name}
                      </option>
                    ))}
                  </Select>
                  <fieldset className="space-y-1 text-sm">
                    <legend className="mb-1 font-medium text-gray-700">Scopes</legend>
                    <label className="flex gap-2">
                      <input type="checkbox" name="audits:write" defaultChecked /> Upload audits
                    </label>
                    <label className="flex gap-2">
                      <input type="checkbox" name="otlp:write" defaultChecked /> Send traces
                    </label>
                  </fieldset>
                  <Button type="submit">Create key</Button>
                </form>
              )}
            </Card>
            <Card title="New project">
              <form action={createProject} className="space-y-3">
                <Input label="Name" name="name" required />
                {me.plan.client_workspaces && <Input label="Client (agency workspaces)" name="client_name" />}
                <Button type="submit" variant="secondary">
                  Create project
                </Button>
              </form>
            </Card>
          </div>
        )}
      </div>
    </>
  );
}
