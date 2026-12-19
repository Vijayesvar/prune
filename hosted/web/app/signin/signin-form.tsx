"use client";

import { signIn } from "next-auth/react";
import { useFormState, useFormStatus } from "react-dom";
import { Button, Input, Notice } from "@/components/ui";

type State = { sent: boolean; error?: string };

function Submit() {
  const { pending } = useFormStatus();
  return (
    <Button type="submit" disabled={pending} className="w-full">
      {pending ? "Sending…" : "Email me a sign-in link"}
    </Button>
  );
}

export function SignInForm({ github, sendLink }: {
  github: boolean;
  sendLink: (s: State, f: FormData) => Promise<State>;
}) {
  const [state, action] = useFormState(sendLink, { sent: false });
  return (
    <div className="space-y-6">
      {github && (
        <Button variant="secondary" className="w-full" onClick={() => signIn("github", { callbackUrl: "/workflows" })}>
          Continue with GitHub
        </Button>
      )}
      <form action={action} className="space-y-3">
        <Input label="Work email" name="email" type="email" required autoComplete="email" />
        <Submit />
      </form>
      {state.sent && <Notice>Check your inbox. The link works for 15 minutes.</Notice>}
      {state.error && <Notice tone="error">{state.error}</Notice>}
    </div>
  );
}
