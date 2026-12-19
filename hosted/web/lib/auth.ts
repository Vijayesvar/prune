import type { NextAuthOptions } from "next-auth";
import CredentialsProvider from "next-auth/providers/credentials";
import GitHubProvider from "next-auth/providers/github";
import { getServerSession } from "next-auth";
import { redirect } from "next/navigation";

export const API_URL = process.env.PRUNE_API_URL ?? "http://localhost:8000";

const providers: NextAuthOptions["providers"] = [
  // Email magic links: the API emails a signed link; this provider exchanges it for a session.
  CredentialsProvider({
    id: "magic",
    name: "Email link",
    credentials: { token: { label: "token", type: "text" } },
    async authorize(credentials) {
      if (!credentials?.token) return null;
      const res = await fetch(`${API_URL}/v1/auth/verify`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ token: credentials.token }),
        cache: "no-store",
      });
      if (!res.ok) return null;
      const { email } = (await res.json()) as { email: string };
      return { id: email, email };
    },
  }),
];

if (process.env.GITHUB_ID && process.env.GITHUB_SECRET) {
  providers.unshift(
    GitHubProvider({ clientId: process.env.GITHUB_ID, clientSecret: process.env.GITHUB_SECRET }),
  );
}

export const authOptions: NextAuthOptions = {
  providers,
  session: { strategy: "jwt" },
  pages: { signIn: "/signin" },
  callbacks: {
    async jwt({ token, profile }) {
      if (profile && "login" in profile) token.gh = String((profile as { login: string }).login);
      return token;
    },
    async session({ session, token }) {
      if (session.user) (session.user as { gh?: string }).gh = token.gh as string | undefined;
      return session;
    },
  },
};

export const githubEnabled = Boolean(process.env.GITHUB_ID && process.env.GITHUB_SECRET);

/** The signed-in user, or a redirect to sign-in. */
export async function requireUser(): Promise<{ email: string; name?: string | null; gh?: string }> {
  const session = await getServerSession(authOptions);
  if (!session?.user?.email) redirect("/signin");
  const u = session.user as { email: string; name?: string | null; gh?: string };
  return u;
}
