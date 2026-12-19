import { revalidatePath } from "next/cache";
import { api } from "@/lib/api";
import type { Me, Member } from "@/lib/types";
import { Button, Card, Input, PageTitle, Select, Table, Td } from "@/components/ui";

async function addMember(form: FormData) {
  "use server";
  await api("/v1/members", {
    method: "POST",
    body: JSON.stringify({ email: String(form.get("email")), role: String(form.get("role")) }),
  });
  revalidatePath("/settings/members");
}

async function removeMember(form: FormData) {
  "use server";
  await api(`/v1/members/${Number(form.get("id"))}`, { method: "DELETE" });
  revalidatePath("/settings/members");
}

export default async function MembersPage() {
  const [me, members] = await Promise.all([api<Me>("/v1/me"), api<Member[]>("/v1/members")]);
  const admin = me.role !== "member";
  return (
    <>
      <PageTitle sub="Members see every workflow in this organisation.">Members</PageTitle>
      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <Table head={["Email", "Name", "Role", ""]}>
            {members.map((m) => (
              <tr key={m.id}>
                <Td>{m.email}</Td>
                <Td>{m.name ?? "—"}</Td>
                <Td>{m.role}</Td>
                <Td className="text-right">
                  {admin && m.role !== "owner" && (
                    <form action={removeMember}>
                      <input type="hidden" name="id" value={m.id} />
                      <Button variant="danger">Remove</Button>
                    </form>
                  )}
                </Td>
              </tr>
            ))}
          </Table>
        </Card>
        {admin && (
          <Card title="Add member">
            <form action={addMember} className="space-y-3">
              <Input label="Email" name="email" type="email" required />
              <Select label="Role" name="role">
                <option value="member">Member</option>
                <option value="admin">Admin</option>
              </Select>
              <Button type="submit">Add</Button>
              <p className="text-xs text-gray-500">They get access the next time they sign in with this email.</p>
            </form>
          </Card>
        )}
      </div>
    </>
  );
}
