import Link from "next/link";
import { api } from "@/lib/api";
import { Card, Empty, PageTitle } from "@/components/ui";

type DiffResponse = { diff: Record<string, unknown>; markdown: string };

export default async function DiffPage({ searchParams }: { searchParams: { a?: string; b?: string } }) {
  const a = Number(searchParams.a);
  const b = Number(searchParams.b);
  if (!a || !b) {
    return (
      <>
        <PageTitle>Compare audits</PageTitle>
        <Empty>Pick two audits from a workflow&apos;s history.</Empty>
      </>
    );
  }
  const d = await api<DiffResponse>(`/v1/audits/${a}/diff/${b}`);
  return (
    <>
      <PageTitle sub={`Audit #${a} → audit #${b}`}>What changed</PageTitle>
      <Card
        actions={
          <div className="flex gap-3 text-sm">
            <Link className="text-brand hover:underline" href={`/audits/${a}`}>#{a}</Link>
            <Link className="text-brand hover:underline" href={`/audits/${b}`}>#{b}</Link>
          </div>
        }
      >
        <pre className="whitespace-pre-wrap font-mono text-sm leading-6">
          <code>{d.markdown}</code>
        </pre>
      </Card>
    </>
  );
}
