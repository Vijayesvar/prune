import { apiRaw } from "@/lib/api";

export const dynamic = "force-dynamic";

export async function GET(_: Request, { params }: { params: { id: string } }) {
  const res = await apiRaw(`/v1/audits/${Number(params.id)}/report`);
  return new Response(await res.text(), {
    status: res.status,
    headers: {
      "content-type": "text/html; charset=utf-8",
      "content-security-policy": res.headers.get("content-security-policy") ?? "default-src 'none'",
    },
  });
}
