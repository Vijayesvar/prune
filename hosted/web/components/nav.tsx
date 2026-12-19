import Link from "next/link";
import { cookies } from "next/headers";
import { revalidatePath } from "next/cache";
import type { Me } from "@/lib/types";

const LINKS = [
  ["/workflows", "Workflows"],
  ["/alerts", "Alerts"],
  ["/settings/api-keys", "API keys"],
  ["/settings/members", "Members"],
  ["/settings/brand", "Brand"],
  ["/settings/billing", "Billing"],
] as const;

async function switchOrg(form: FormData) {
  "use server";
  cookies().set("prune_org", String(form.get("org")), { httpOnly: true, sameSite: "lax", path: "/" });
  revalidatePath("/", "layout");
}

export function Nav({ me }: { me: Me }) {
  return (
    <header className="border-b border-gray-200 bg-white">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-6 px-6 py-3">
        <Link href="/workflows" className="text-lg font-bold text-brand">
          Prune
        </Link>
        <nav className="flex flex-wrap gap-4 text-sm text-gray-700">
          {LINKS.map(([href, label]) => (
            <Link key={href} href={href} className="hover:text-brand">
              {label}
            </Link>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-3 text-sm text-gray-600">
          {me.orgs.length > 1 && (
            <form action={switchOrg} className="flex items-center gap-1">
              <label htmlFor="org" className="sr-only">
                Organisation
              </label>
              <select id="org" name="org" defaultValue={me.org_id} className="rounded border border-gray-300 px-2 py-1">
                {me.orgs.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.name}
                  </option>
                ))}
              </select>
              <button className="rounded border border-gray-300 px-2 py-1">Switch</button>
            </form>
          )}
          <span className="rounded bg-gray-100 px-2 py-0.5 text-xs uppercase">{me.plan.name}</span>
          <span>{me.email}</span>
          <Link href="/api/auth/signout" className="hover:text-brand">
            Sign out
          </Link>
        </div>
      </div>
    </header>
  );
}
