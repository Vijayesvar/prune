"use client";

import { signIn } from "next-auth/react";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

function Verify() {
  const token = useSearchParams().get("token");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!token) {
      setError("This link is missing its token.");
      return;
    }
    signIn("magic", { token, redirect: false }).then((r) => {
      if (r?.ok) window.location.replace("/workflows");
      else setError("This link has expired or was already used. Request a new one.");
    });
  }, [token]);
  return (
    <main className="mx-auto mt-24 max-w-sm px-6 text-sm">
      {error ? (
        <p role="alert">
          {error} <a className="text-brand underline" href="/signin">Back to sign in</a>
        </p>
      ) : (
        <p>Signing you in…</p>
      )}
    </main>
  );
}

export default function VerifyPage() {
  return (
    <Suspense>
      <Verify />
    </Suspense>
  );
}
