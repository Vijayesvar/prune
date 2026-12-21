# Security

## Reporting a problem

Please do not open a public issue for a security problem. Use GitHub's private vulnerability
reporting: the **Security** tab of this repository, then **Report a vulnerability**. You will get a
reply within 7 days.

## What Prune does with your data

- Model API keys are read from environment variables only and never written to disk or logs.
- Prune runs your team on your machine or CI runner. Tool calls are recorded and replayed, and tools
  listed in `workflow.side_effect_tools` are always mocked.
- `prune push` (for the planned hosted app) uploads metrics, verdicts and the report only; task data is
  hashed unless `share_examples` is set.

## Supported versions

Security fixes go into the latest release only.
