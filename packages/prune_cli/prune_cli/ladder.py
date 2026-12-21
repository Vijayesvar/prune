"""``prune screen``, ``prune promote`` and ``prune quick``: useful answers before an eval set exists.

Level 0 is ``prune traces`` (free). Level 1 is ``prune screen``: leave-one-out compared with the
full team's own answers, no expected answers or scorer. Level 2 is ``prune audit``. ``prune quick``
runs levels 0 and 1 from one trace export, and ``prune promote`` turns a screen's inputs into draft
audit tasks.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import typer
from prune_core.config import PruneConfig
from prune_core.datasets import DatasetError, sample_tasks, write_jsonl
from prune_core.models import ScreenResult, ScreenVerdict, Task
from prune_core.report.screen import VERDICT_TEXT, summary_lines, write_screen_outputs
from prune_core.stats import holdout_needed
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from prune_cli.app import (
    CONFIG_OPT,
    DEFAULT_MIN_RUNS,
    EXIT_OK,
    LATEST,
    _adapter_and_target,
    _agent_col,
    _fail,
    _load,
    _progress,
    _reject_todo_tasks,
    _show,
    _store,
    _tasks,
    _trace_report,
    app,
    console,
    err,
    print_trace_summary,
)

DRAFT = "full_team_draft"
QUICK_UNSET_BUDGET_LIMIT = 5.0
"""``prune quick`` will not spend more than this without ``experiment.budget_usd`` or ``--budget`` set."""

COLOURS = {ScreenVerdict.NO_CHANGE_SEEN: "green", ScreenVerdict.CHANGES_ANSWERS: "red",
           ScreenVerdict.UNCLEAR: "yellow", ScreenVerdict.NOT_REMOVABLE: "dim", ScreenVerdict.NEVER_RAN: "bold red"}


# ---------------------------------------------------------------- inputs


def _first_agent(t: Task) -> str:
    return str((t.input or {}).get("_first_agent") or (t.tags[0] if t.tags else "unknown"))


def _inputs_from_file(path: Path) -> list[Task]:
    """One input per line: a JSON object, or plain text kept as ``{"input": text}``."""
    tasks = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as e:
        raise _fail(f"{path}: {e}") from e
    for line in lines:
        text = line.strip()
        if not text or text.startswith("//"):
            continue
        value: Any
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            value = text
        tasks.append(Task(id=f"i{len(tasks) + 1}", input=value if isinstance(value, dict) else {"input": value}))
    return tasks


def screen_tasks(cfg: PruneConfig, store: Any, traces_file: Path | None, source: str | None,
                 inputs_file: Path | None, n: int | None) -> tuple[list[Task], str]:
    """Inputs for a screen: from traces, an inputs file, or the task file (expected answers ignored)."""
    want = n or cfg.screen.inputs
    seed = cfg.experiment.seed
    if traces_file is not None:
        if source not in ("langsmith", "otel", "opik"):
            raise _fail("--from must be langsmith, otel or opik")
        from prune_core.datasets.importers import import_file

        try:
            imported = import_file(source, traces_file)
        except (OSError, ValueError, DatasetError) as e:
            raise _fail(f"{traces_file}: {e}") from e
        for key, value in imported.fixtures.items():
            store.put_fixture(key, value)
        tasks = sample_tasks(imported.tasks, want, seed, _first_agent)
        label = f"{traces_file.name} ({source})"
    elif inputs_file is not None:
        tasks = sample_tasks(_inputs_from_file(inputs_file), want, seed)
        label = inputs_file.name
    else:
        tasks = sample_tasks(_tasks(cfg, store), want, seed)
        _reject_todo_tasks(tasks)
        label = Path(cfg.dataset.path).name
    tasks = [t.model_copy(update={"expected": None, "expected_source": None}) for t in tasks]
    if len(tasks) < cfg.screen.min_inputs:
        raise _fail(f"a screen needs at least {cfg.screen.min_inputs} inputs; {label} gave {len(tasks)}")
    return tasks, label


# ---------------------------------------------------------------- run and print


def _budget_set(cfg: PruneConfig, budget: float | None) -> bool:
    return budget is not None or "budget_usd" in cfg.experiment.model_fields_set


def run_screen(cfg: PruneConfig, tasks: list[Task], label: str, *, store: Any, budget: float | None,
               idle: dict[str, str] | None = None, confirm: bool = False, yes: bool = False,
               out: Path | None = None) -> ScreenResult:
    """Estimate, optionally ask before spending, run the screen and write its files."""
    from prune_core.engine.screen import Screen

    adapter, target = _adapter_and_target(cfg)
    prog, cb = _progress()
    sc = Screen(config=cfg, adapter=adapter, target=target, tasks=tasks, store=store, progress=cb,
                budget_usd=budget, trace_idle=dict(idle or {}), input_source=label, resume=True)
    store.delete_trials(sc.audit.config_hash)
    runs, per_run = asyncio.run(sc.estimate())
    est = None if per_run is None else runs * per_run
    cap = budget if budget is not None else cfg.experiment.budget_usd
    console.print(f"Screen plan: {len(tasks)} inputs, {runs} runs, estimated cost "
                  + ("unknown (model prices unknown)" if est is None else f"${est:.4f}") + f" (budget ${cap:.2f}).")
    if confirm and not yes:
        if est is not None and est > QUICK_UNSET_BUDGET_LIMIT and not _budget_set(cfg, budget):
            raise _fail(f"the screen would cost about ${est:.2f}, over ${QUICK_UNSET_BUDGET_LIMIT:.0f}. Set "
                        "experiment.budget_usd in prune.yaml or pass --budget, then run again.")
        try:
            go = typer.confirm("Run the screen?", default=True)
        except typer.Abort as e:
            raise _fail("no answer to the prompt: run with --yes to spend without asking") from e
        if not go:
            raise typer.Exit(EXIT_OK)
    with prog:
        result = asyncio.run(sc.run())
    out_dir = out or cfg.resolve(cfg.output.dir) / "screen" / datetime.now().strftime("%Y%m%d-%H%M%S")
    paths = write_screen_outputs(result, out_dir, sc.reference_outputs())
    latest = cfg.resolve(cfg.output.dir) / LATEST
    if out is None:
        import shutil

        latest.mkdir(parents=True, exist_ok=True)
        for p in paths.values():
            shutil.copyfile(p, latest / p.name)
    console.print(f"Written to [bold]{escape(_show(out_dir))}[/]: " + ", ".join(p.name for p in paths.values()))
    return result


def print_screen_summary(result: ScreenResult, out: Console = console) -> None:
    """Table of agents, then what it means and what to do next."""
    for line in summary_lines(result):
        out.print(escape(line))
    if result.findings:
        table = Table(title=f"Prune screen: {escape(result.workflow)} ({result.n_inputs} inputs)", title_justify="left")
        _agent_col(table, [f.agent_id for f in result.findings])
        for col in ("Verdict", "Agrees with full team", "Full team with itself", "Cost share"):
            table.add_column(col, justify="left" if col == "Verdict" else "right")
        for f in result.findings:
            table.add_row(escape(f.agent_id), f"[{COLOURS[f.verdict]}]{VERDICT_TEXT[f.verdict]}[/]",
                          "n/a" if f.agreement is None else f"{f.agreement:.0%}",
                          "n/a" if f.floor is None else f"{f.floor:.0%}",
                          "n/a" if f.cost_share is None else f"{f.cost_share:.0%}")
        out.print(table)
        for f in result.findings:
            if f.reasons and f.verdict is not ScreenVerdict.NOT_REMOVABLE:
                out.print(f"[dim]{escape(f.agent_id)}: {escape('; '.join(f.reasons))}[/]")
    out.print(f"[dim]{escape(result.limits)}[/]")
    for w in result.warnings:
        out.print(f"[yellow]{escape(w)}[/]")
    for step in result.next_steps:
        out.print(escape(step))
    out.print(f"{result.runs} runs, ${result.spend_usd:.4f} spent" +
              (f", {result.judge_calls} judge calls" if result.judge_calls else "") + ".")


# ---------------------------------------------------------------- commands


@app.command()
def screen(
    config: Path = CONFIG_OPT,
    traces_file: Path | None = typer.Option(None, "--traces", help="Trace export to take inputs from."),
    source: str | None = typer.Option(None, "--from", help="langsmith, otel or opik (with --traces)."),
    inputs_file: Path | None = typer.Option(None, "--inputs", help="File with one input per line."),
    n: int | None = typer.Option(None, "--n", help="Inputs to sample (default screen.inputs, 30)."),
    budget: float | None = typer.Option(None, "--budget", help="Override experiment.budget_usd."),
    out: Path | None = typer.Option(None, "--out", help="Output folder (default: output.dir/screen/<timestamp>)."),
) -> None:
    """Find agents whose removal leaves the answers unchanged. No expected answers or scorer needed."""
    cfg = _load(config)
    store = _store(cfg)
    try:
        tasks, label = screen_tasks(cfg, store, traces_file, source, inputs_file, n)
        result = run_screen(cfg, tasks, label, store=store, budget=budget, out=out)
    finally:
        store.close()
    print_screen_summary(result)


@app.command()
def promote(
    config: Path = CONFIG_OPT,
    source: Path | None = typer.Option(None, "--from-screen", help="screen_inputs.jsonl (default: the latest screen)."),
    out: Path = typer.Option(Path("evals/tasks.promoted.jsonl"), "--out", help="Task file to write."),
) -> None:
    """Turn a screen's inputs and the full team's answers into draft audit tasks for you to check."""
    if source is None:
        base = Path(".prune")
        if config.exists():
            cfg = _load(config)
            base = cfg.resolve(cfg.output.dir)
        source = base / LATEST / "screen_inputs.jsonl"
    if not source.exists():
        raise _fail(f"{_show(source)} not found. Run prune screen or prune quick first.")
    rows = [json.loads(line) for line in source.read_text(encoding="utf-8").splitlines() if line.strip()]
    tasks = [Task(id=str(r["id"]), input=r.get("input") or {}, expected=r.get("output"), expected_source=DRAFT)
             for r in rows]
    write_jsonl(tasks, out)
    console.print(f"Wrote {len(tasks)} draft tasks to [bold]{escape(_show(out))}[/].")
    err.print("[yellow]Each expected answer is the full team's own answer, not a checked one. Read them and fix "
              "the wrong ones, then delete the \"expected_source\" line from each task you checked. prune audit "
              "refuses a file of unchecked drafts unless you pass --accept-drafts.[/]")
    need = holdout_needed(0.05, 0.9)
    if len(tasks) < need:
        console.print(f"{len(tasks)} tasks; a 5-point audit needs about {need}. Add more before auditing.")


@app.command()
def quick(
    traces_file: Path = typer.Option(..., "--traces", help="Trace export: JSON or JSONL."),
    source: str = typer.Option(..., "--from", help="langsmith, otel or opik."),
    config: Path = CONFIG_OPT,
    n: int | None = typer.Option(None, "--n", help="Inputs to screen (default screen.inputs, 30)."),
    budget: float | None = typer.Option(None, "--budget", help="Override experiment.budget_usd."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Spend without asking."),
    min_runs: int = typer.Option(DEFAULT_MIN_RUNS, "--min-runs", help="Traces needed to call an agent dead."),
) -> None:
    """Dead agents from traces, then a screen of the rest. Tells you what a full audit would need."""
    cfg = _load(config)
    console.print("[bold]Step 1 of 2: agents in your traces[/] (free)")
    rep = _trace_report(cfg, traces_file, source, min_runs)
    print_trace_summary(rep)
    idle = {a.agent_id: f"made no call in {rep.n_runs} of {rep.n_runs} traced runs; check the routing before "
                        "deleting it" for a in rep.dead}
    console.print("\n[bold]Step 2 of 2: screen the other agents[/] (runs your team)")
    store = _store(cfg)
    try:
        tasks, label = screen_tasks(cfg, store, traces_file, source, None, n)
        result = run_screen(cfg, tasks, label, store=store, budget=budget, idle=idle, confirm=True, yes=yes)
    finally:
        store.close()
    print_screen_summary(result)
    quiet = [f.agent_id for f in result.no_change]
    need = holdout_needed(0.05, cfg.experiment.confidence)
    console.print("\n[bold]Summary[/]")
    console.print(f"  Dead in traces: {escape(', '.join(a.agent_id for a in rep.dead) or 'none')}")
    console.print(f"  No change seen: {escape(', '.join(quiet) or 'none')}")
    console.print(f"  To confirm and get a lock file: [bold]prune promote[/], check the draft answers, add tasks up "
                  f"to about {need} for a 5-point margin, then [bold]prune audit[/].")
