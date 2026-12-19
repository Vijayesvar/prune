import Link from "next/link";
import { API_URL } from "@/lib/auth";
import { Card, PageTitle } from "@/components/ui";

export default function Onboarding() {
  const steps: [string, string][] = [
    ["Install Prune and audit your team locally", "pip install prune-agents\nprune init\nprune audit"],
    ["Log in to the hosted app with an API key", `prune login --api-key <your key> --api-url ${API_URL}`],
    ["Send the results (metrics, verdicts and the report only)", "prune push"],
  ];
  return (
    <>
      <PageTitle sub="Prune runs on your machine or in CI. The hosted app only stores what you push.">
        Get started
      </PageTitle>
      <div className="space-y-4">
        <Card>
          <p className="text-sm">
            1. Create an API key on the <Link className="text-brand underline" href="/settings/api-keys">API keys</Link>{" "}
            page.
          </p>
        </Card>
        {steps.map(([title, code], i) => (
          <Card key={title}>
            <p className="mb-2 text-sm">
              {i + 2}. {title}
            </p>
            <pre className="overflow-x-auto rounded bg-gray-900 p-3 text-sm text-gray-100">
              <code>{code}</code>
            </pre>
          </Card>
        ))}
        <Card>
          <p className="text-sm">
            Optional: point your OpenTelemetry exporter at <code>{API_URL}/v1/otlp/v1/traces</code> with header{" "}
            <code>Authorization: Bearer &lt;key&gt;</code> to see live cost share per agent. Prompt and completion text is
            dropped on arrival.
          </p>
        </Card>
      </div>
    </>
  );
}
