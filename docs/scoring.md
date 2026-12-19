# Scoring and calibration

## Built-in scorers

| type | Score | Options |
|---|---|---|
| `exact` | 1 if the output (or `field`) equals the expected value | `field`, `value` |
| `contains` | 1 if the expected text appears in the output | `field` |
| `regex` | 1 if the pattern matches | `pattern` |
| `json_match` | fraction of listed fields that match | `fields` |
| `numeric` | 1 within tolerance | `tolerance`, `rel_tolerance` |
| `python` | your function `(task, output) -> float` | `path: "module:function"` |
| `llm_judge` | a judge model scores against a rubric | `rubric` (file or text), `rubric_text` |
| `reference_similarity` | a judge model compares with `reference_output` | |

Several quality scorers combine into a weighted mean (`weight`).

## The LLM judge

The judge runs at temperature 0, its answers are cached by input hash (re-runs and resumes do not
pay twice), malformed answers are retried up to `max_retries`, and its spend is reported
separately from the audit's. Configure it under `scoring.judge`.

## Calibration

A judge you have not checked is a guess. Run:

```bash
prune calibrate --samples 10
```

Prune shows ten judged outputs; you say whether you agree. The agreement rate is stored in
`.prune/calibration.json` and printed in every report. Reports warn when the judge has not been
calibrated or agreement is below 80%.

## Constraints

Any scorer can be a constraint metric: give it a `metric` name, a `type` and a `rule`. Built-in
metrics `failure_rate` and `latency_p95` need no type.
