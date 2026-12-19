import { githubEnabled, API_URL } from "@/lib/auth";
import { SignInForm } from "./signin-form";

async function sendLink(_: { sent: boolean; error?: string }, form: FormData) {
  "use server";
  const email = String(form.get("email") ?? "").trim();
  if (!/^[^@\s]+@[^@\s]+$/.test(email)) return { sent: false, error: "Enter a valid email address." };
  try {
    const res = await fetch(`${API_URL}/v1/auth/magic-link`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ email }),
      cache: "no-store",
    });
    if (!res.ok) return { sent: false, error: "Could not send the link. Try again." };
  } catch {
    return { sent: false, error: "The Prune API is not reachable." };
  }
  return { sent: true };
}

export default function SignInPage() {
  return (
    <main className="mx-auto mt-24 max-w-sm px-6">
      <h1 className="mb-1 text-2xl font-semibold">Sign in to Prune</h1>
      <p className="mb-6 text-sm text-gray-600">Track audits, cost share and alerts for your agent teams.</p>
      <SignInForm github={githubEnabled} sendLink={sendLink} />
    </main>
  );
}
