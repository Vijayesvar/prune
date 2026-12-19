import { apiRaw } from "@/lib/api";

export const dynamic = "force-dynamic";

export async function GET(_: Request, { params }: { params: { id: string } }) {
  const res = await apiRaw(`/v1/audits/${Number(params.id)}/pdf`);
  if (!res.ok) {
    const body = (await res.json().catch(() => ({}))) as { detail?: string };
    return new Response(body.detail ?? "PDF not available", { status: res.status });
  }
  return new Response(await res.arrayBuffer(), {
    headers: {
      "content-type": "application/pdf",
      "content-disposition": res.headers.get("content-disposition") ?? "attachment",
    },
  });
}
