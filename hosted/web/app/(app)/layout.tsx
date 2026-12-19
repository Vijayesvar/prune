import { Nav } from "@/components/nav";
import { api, ApiError } from "@/lib/api";
import type { Me } from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function AppLayout({ children }: { children: React.ReactNode }) {
  let me: Me;
  try {
    me = await api<Me>("/v1/me");
  } catch (e) {
    const msg = e instanceof ApiError ? e.message : "The Prune API is not reachable.";
    return (
      <main className="mx-auto mt-24 max-w-md px-6 text-sm">
        <h1 className="mb-2 text-lg font-semibold">Something went wrong</h1>
        <p role="alert">{msg}</p>
      </main>
    );
  }
  return (
    <>
      <Nav me={me} />
      <main className="mx-auto max-w-6xl px-6 py-8">{children}</main>
    </>
  );
}
