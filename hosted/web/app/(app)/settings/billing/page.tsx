import { redirect } from "next/navigation";
import { api } from "@/lib/api";
import type { Me, Plan } from "@/lib/types";
import { Button, Card, Notice, PageTitle } from "@/components/ui";

type Sub = { plan: Plan; status: string; provider: string | null; current_period_end: string | null; plans: Plan[] };

async function checkout(form: FormData) {
  "use server";
  const { url } = await api<{ url: string }>("/v1/billing/checkout", {
    method: "POST",
    body: JSON.stringify({ plan: String(form.get("plan")) }),
  });
  redirect(url);
}

const ORDER = ["free", "pro", "agency", "enterprise"];
const rank = (name: string) => ORDER.indexOf(name);

const FEATURES: [keyof Plan, string][] = [
  ["alerts", "Email and Slack alerts"],
  ["ci_comments", "CI pull request comments"],
  ["pdf", "PDF reports"],
  ["branded_pdf", "White-label PDFs"],
  ["client_workspaces", "Client workspaces"],
];

export default async function BillingPage({ searchParams }: { searchParams: { test_checkout?: string } }) {
  const [me, sub] = await Promise.all([api<Me>("/v1/me"), api<Sub>("/v1/billing/subscription")]);
  return (
    <>
      <PageTitle
        sub={`You are on ${sub.plan.name}${sub.status !== "active" ? ` (${sub.status})` : ""}${
          sub.current_period_end ? `, renews ${sub.current_period_end.slice(0, 10)}` : ""
        }.`}
      >
        Billing
      </PageTitle>
      {searchParams.test_checkout && (
        <div className="mb-6">
          <Notice>
            Billing keys are not configured, so no real checkout was opened (test mode for the{" "}
            {searchParams.test_checkout} plan).
          </Notice>
        </div>
      )}
      <div className="grid gap-4 md:grid-cols-4">
        {sub.plans.map((p) => (
          <Card key={p.name} className={p.name === sub.plan.name ? "ring-2 ring-brand" : undefined}>
            <h2 className="text-lg font-semibold capitalize">{p.name}</h2>
            <p className="mb-3 text-sm text-gray-600">
              {p.price_usd_month === null ? "Contact us" : p.price_usd_month === 0 ? "Free" : `$${p.price_usd_month}/month`}
            </p>
            <ul className="mb-4 space-y-1 text-sm">
              <li>{p.max_workflows === null ? "Unlimited workflows" : `${p.max_workflows} workflow${p.max_workflows > 1 ? "s" : ""}`}</li>
              <li>{p.history_days ? `${p.history_days}-day history` : "Full history"}</li>
              {FEATURES.filter(([k]) => p[k]).map(([, label]) => (
                <li key={label}>{label}</li>
              ))}
            </ul>
            {(p.name === "pro" || p.name === "agency") && rank(p.name) > rank(sub.plan.name) && me.role !== "member" && (
              <form action={checkout}>
                <input type="hidden" name="plan" value={p.name} />
                <Button type="submit">Upgrade</Button>
              </form>
            )}
          </Card>
        ))}
      </div>
    </>
  );
}
