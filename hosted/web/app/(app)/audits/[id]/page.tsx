import Link from "next/link";
import { api } from "@/lib/api";
import { day, pct, signed, usd } from "@/lib/format";
import type { AuditSummary, Me } from "@/lib/types";
import { Card, PageTitle } from "@/components/ui";

type AuditDetail = AuditSummary & {
  results: { workflow: { name: string }; recommended: { removed: string[] } | null; warnings: string[] };
};

export default async function AuditPage({ params }: { params: { id: string } }) {
  const id = Number(params.id);
  const [a, me] = await Promise.all([api<AuditDetail>(`/v1/audits/${id}`), api<Me>("/v1/me")]);
  const removed = a.results.recommended?.removed ?? [];
  return (
    <>
      <PageTitle sub={`${day(a.created_at)} · ${a.source}${a.commit_sha ? ` · ${a.commit_sha.slice(0, 7)}` : ""}`}>
        <Link className="hover:underline" href={`/workflows/${a.workflow_id}`}>
          {a.results.workflow.name}
        </Link>{" "}
        audit #{a.id}
      </PageTitle>
      <div className="mb-6 grid gap-4 sm:grid-cols-4">
        {[
          ["Recommended cut", removed.length ? removed.join(", ") : "nothing"],
          ["Cost saving", pct(a.cost_saving_pct)],
          ["Quality change", signed(a.quality_change)],
          ["Audit spend", usd(a.spend_usd)],
        ].map(([k, v]) => (
          <Card key={k}>
            <p className="text-xs uppercase text-gray-500">{k}</p>
            <p className="mt-1 text-lg font-semibold">{v}</p>
          </Card>
        ))}
      </div>
      <Card
        title="Report"
        actions={
          <div className="flex gap-3 text-sm">
            <a className="text-brand hover:underline" href={`/audits/${id}/report`} target="_blank" rel="noreferrer">
              Open in new tab
            </a>
            {me.plan.pdf ? (
              <a className="text-brand hover:underline" href={`/audits/${id}/pdf`}>
                Download PDF
              </a>
            ) : (
              <Link className="text-gray-500 hover:underline" href="/settings/billing">
                PDF export needs Pro
              </Link>
            )}
          </div>
        }
      >
        {/* Strict CSP from the API forbids scripts; the sandbox (no allow-scripts) enforces it again. */}
        <iframe title="Audit report" src={`/audits/${id}/report`} sandbox="allow-same-origin" className="h-[70vh] w-full rounded border" />
      </Card>
    </>
  );
}
