"""Prune command-line interface.

Exit codes: 0 success, 1 user or config error, 2 budget stopped the audit,
3 ``check`` found something to act on.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import typer
from prune_core import __version__
from prune_core.config import DEFAULT_CONFIG_TEMPLATE, ConfigError, PruneConfig, load_config
from prune_core.datasets import DatasetError, load_jsonl, sample_tasks, write_jsonl
from prune_core.models import AuditResult, DowngradeVerdict, Task, Verdict
from prune_core.report import (
    DOWNGRADE_LABELS,
    VERDICT_LABEL,
    accuracy_lines,
    diff_results,
    evidence_line,
    final_check_line,
    fmt_ci,
    hash_examples,
    load_results,
    render_diff_markdown,
    render_html,
    saved_per_1k,
    saving_of,
    write_outputs,
)
from prune_core.traces import (
    DEFAULT_MIN_RUNS,
    NO_CHARGE,
    STATUS_LABEL,
    AgentMatcher,
    TraceReport,
    TraceStatus,
    dead_line,
    read_runs,
    summarise,
    write_trace_outputs,
)
from rich.console import Console
from rich.markup import escape
from rich.progress import BarColumn, Progress, TaskProgressColumn, TextColumn
from rich.table import Table

EXIT_OK, EXIT_USER, EXIT_BUDGET, EXIT_CHECK, EXIT_BASELINE = 0, 1, 2, 3, 4

app = typer.Typer(
    name="prune",
    help="Find which agents in a multi-agent AI system add nothing, prove it, and output a smaller team.",
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
)
dataset_app = typer.Typer(help="Import traces and build task files.", no_args_is_help=True)
pricing_app = typer.Typer(help="Manage the model pricing table.", no_args_is_help=True)
app.add_typer(dataset_app, name="dataset")
app.add_typer(pricing_app, name="pricing")

console = Console(highlight=False, legacy_windows=False)
err = Console(stderr=True, highlight=False, legacy_windows=False)

CONFIG_OPT = typer.Option("prune.yaml", "--config", "-c", help="Path to prune.yaml.")


class UserError(Exception):
    """An error caused by user input; printed without a traceback, exit 1."""


def _exit_if_baseline_failed(result: AuditResult) -> None:
    if result.baseline_failed:
        err.print("[bold red]error:[/] the full team's runs failed or could not be scored, so no agent "
                  "was tested.")
        for w in result.warnings:
            if _is_baseline_warning(w):
                err.print(f"  {escape(w)}")
        raise typer.Exit(EXIT_BASELINE)


def _fail(msg: str, code: int = EXIT_USER) -> typer.Exit:
    err.print(f"[bold red]error:[/] {escape(str(msg))}")
    return typer.Exit(code)


def _version_cb(value: bool) -> None:
    if value:
        console.print(f"prune {__version__}")
        raise typer.Exit()


@app.callback()
def _root(version: bool = typer.Option(False, "--version", callback=_version_cb, is_eager=True,
                                       help="Show the version and exit.")) -> None:
    """Prune: audit an agent team and find the agents it can do without."""


# ---------------------------------------------------------------- helpers


def _load(config_path: Path) -> PruneConfig:
    try:
        cfg = load_config(config_path)
    except ConfigError as e:
        raise _fail(str(e)) from e
    base = str(cfg.base_dir)
    if base not in sys.path:
        sys.path.insert(0, base)
    return cfg


def _adapter_and_target(cfg: PruneConfig) -> tuple[Any, Any]:
    from prune_core.adapters import get_adapter, load_target

    try:
        adapter = get_adapter(cfg.workflow)
    except ImportError as e:
        raise _fail(str(e)) from e
    try:
        target = load_target(cfg.workflow.target)
    except (ImportError, AttributeError) as e:
        raise _fail(f"cannot import workflow target {cfg.workflow.target!r}: {e}") from e
    if cfg.workflow.variant:
        try:
            load_target(cfg.workflow.variant)
        except (ImportError, AttributeError) as e:
            raise _fail(f"cannot import workflow variant {cfg.workflow.variant!r}: {e}") from e
    return adapter, target


def _tasks(cfg: PruneConfig, store: Any = None) -> list[Task]:
    path = cfg.resolve(cfg.dataset.path)
    try:
        if cfg.dataset.source == "file":
            tasks = load_jsonl(path)
        else:
            from prune_core.datasets.importers import import_file

            imported = import_file(cfg.dataset.source, path)
            if store is not None:
                for key, value in imported.fixtures.items():
                    store.put_fixture(key, value)
            tasks = imported.tasks
    except DatasetError as e:
        raise _fail(str(e)) from e
    except (OSError, ValueError) as e:
        raise _fail(f"{path}: {e}") from e
    return sample_tasks(tasks, cfg.dataset.sample, cfg.experiment.seed)


def _store(cfg: PruneConfig) -> Any:
    from prune_core.store import Store

    return Store(cfg.resolve(cfg.output.dir) / "store.sqlite")


def _out_dir(cfg: PruneConfig) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return cfg.resolve(cfg.output.dir) / stamp


LATEST = "latest"


def _show(path: Path) -> str:
    """A path relative to the current folder when it is inside it (shorter, and no home folder in logs)."""
    try:
        return str(path.resolve().relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(path)


def _copy_to_latest(cfg: PruneConfig, run_dir: Path) -> Path:
    """Mirror a run's files into ``output.dir/latest`` so there is always a stable path."""
    import shutil

    latest = cfg.resolve(cfg.output.dir) / LATEST
    if latest.exists():
        shutil.rmtree(latest)
    shutil.copytree(run_dir, latest)
    return latest


def _default_results(config: Path) -> Path:
    """``<output.dir>/latest/results.json`` for the config in ``config`` (``.prune/`` without one)."""
    if config.exists():
        cfg = _load(config)
        return cfg.resolve(cfg.output.dir) / LATEST / "results.json"
    return Path(".prune") / LATEST / "results.json"


def _parse_pct(value: str) -> float:
    m = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*%?\s*", value)
    if not m:
        raise typer.BadParameter(f"expected a percentage like 10% (got {value!r})")
    return float(m.group(1))


def _progress() -> tuple[Progress, Any]:
    prog = Progress(TextColumn("{task.description}"), BarColumn(), TaskProgressColumn(),
                    TextColumn("{task.completed}/{task.total}"), console=err, transient=True)
    ids: dict[str, Any] = {}

    def cb(label: str, done: int, total: int) -> None:
        if label not in ids:
            ids[label] = prog.add_task(label, total=total)
        prog.update(ids[label], completed=done, total=total)

    return prog, cb


def _is_baseline_warning(w: str) -> bool:
    return "Prune stopped without testing" in w or "baseline runs failed" in w


def spend_line(result: AuditResult) -> str:
    """The audit's spend, worded so simulated runs never read as real money."""
    saved = f"; {result.runs_saved} runs saved" if result.runs_saved else ""
    if result.simulated:
        return f"Simulated spend: ${result.spend_usd:.2f} (fake provider, nothing charged){saved}"
    return (f"Audit spend: ${result.spend_usd:.4f}"
            + (f" (judge ${result.judge_spend_usd:.4f})" if result.judge_spend_usd else "") + saved)


NARROW = 100
"""Below this terminal width the tables drop intervals, the share column and inline notes."""


def print_summary(result: AuditResult, out: Console = console) -> None:
    """Rich table of agents with verdicts and the recommended cut."""
    narrow = out.width < NARROW
    if not result.baseline_failed:
        _print_findings(result, out, narrow)
    out.print(spend_line(result))
    for w in result.warnings:
        if result.baseline_failed and _is_baseline_warning(w):
            continue  # printed once by _exit_if_baseline_failed
        out.print(f"[yellow]warning:[/] {escape(w)}")


def _agent_col(table: Table, names: list[str]) -> None:
    table.add_column("Agent", no_wrap=True, overflow="fold", min_width=min(max(map(len, names), default=5), 30))


def _print_findings(result: AuditResult, out: Console, narrow: bool) -> None:
    unit = "cost" if result.baseline.cost_known else "tokens"
    notes: list[str] = []

    def note(text: str) -> str:
        if not text:
            return ""
        if not narrow:
            return escape(text)
        notes.append(text)
        return f"[{len(notes)}]"

    def quality(ci: Any) -> str:
        return (f"{ci.point:+.3f}" if ci is not None else "n/a") if narrow else fmt_ci(ci)

    acc = result.accuracy
    caption = None
    if acc is not None:
        caption = (f"Ranges are {acc.per_agent_confidence:.1%} intervals; margin ±{acc.margin * 100:g} points. "
                   + ("Tasks and runs per agent are in the report." if narrow else "Tasks / runs per agent."))
    table = Table(title=f"Prune audit: {escape(result.workflow.name)}", title_justify="left",
                  caption=caption, caption_justify="left")
    _agent_col(table, [f.agent_id for f in result.findings])
    table.add_column("Verdict")
    table.add_column("Quality delta" if narrow else "Quality delta [CI]", justify="right")
    table.add_column(f"{unit.title()} saving", justify="right")
    if not narrow:
        table.add_column("Share", justify="right")
        table.add_column("Tasks / runs", justify="right")
    table.add_column("Notes")
    colours = {Verdict.SAFE_TO_CUT: "green", Verdict.IMPROVES: "green", Verdict.KEEP: "red",
               Verdict.INSUFFICIENT: "yellow", Verdict.NOT_REMOVABLE: "dim", Verdict.NEVER_RAN: "dim"}
    for f in result.findings:
        s = saving_of(f)
        row = [escape(f.agent_id), f"[{colours[f.verdict]}]{VERDICT_LABEL[f.verdict]}[/]", quality(f.quality_delta),
               "n/a" if s is None else f"{s:.1f}%"]
        if not narrow:
            row.append(f"{f.cost_share:.0%}")
            row.append(f"{f.n_tasks} / {f.n_trials}" if f.n_trials else "")
        row.append(note((f.reason or "") + (" (low confidence)" if f.low_confidence else "")))
        table.add_row(*row)
    out.print(table)
    rec = result.recommended
    if rec.removed:
        saving = rec.cost_saving_pct if unit == "cost" else rec.token_saving_pct
        status = "validated" if rec.validated else "not validated"
        where = f" on {rec.n_tasks} held-out tasks" if rec.holdout else ""
        out.print(f"[bold]Recommended cut:[/] remove {escape(', '.join(sorted(rec.removed)))} -> "
                  f"{saving:.1f}% {unit} saving, quality {fmt_ci(rec.quality_delta)}{where} ({status})")
        if rec.search_quality_delta is not None:
            out.print(f"  On the search tasks: quality {fmt_ci(rec.search_quality_delta)}")
    else:
        out.print("[bold]Recommended cut:[/] none — keep the whole team"
                  + (f" ({escape(rec.note)})" if rec.note and rec.note != "nothing can be cut" else ""))
    for line in accuracy_lines(result):
        out.print(f"[dim]{escape(line)}[/]")
    if result.downgrades:
        dg = Table(title="Cheaper models (one agent at a time)", title_justify="left")
        _agent_col(dg, [d.agent_id for d in result.downgrades])
        for col, just in (("Tried", "left"), ("Verdict", "left"),
                          ("Quality delta" if narrow else "Quality delta [CI]", "right"),
                          ("Cost change", "right"), ("Notes", "left")):
            dg.add_column(col, justify=just)  # type: ignore[arg-type]
        dg_colours = {DowngradeVerdict.SAFE: "green", DowngradeVerdict.KEEP: "red",
                      DowngradeVerdict.INSUFFICIENT: "yellow", DowngradeVerdict.NOT_APPLIED: "dim",
                      DowngradeVerdict.NOT_CHEAPER: "dim"}
        for d in result.downgrades:
            dg.add_row(escape(d.agent_id), escape(d.to_model),
                       f"[{dg_colours[d.verdict]}]{DOWNGRADE_LABELS[d.verdict]}[/]", quality(d.quality_delta),
                       "n/a" if d.cost_delta is None else f"{d.cost_delta.point:+.1f}%", note(d.reason or ""))
        out.print(dg)
    for i, text in enumerate(notes, start=1):
        out.print(f"  [{i}] {escape(text)}", highlight=False)


def _slim_outputs(adapter: Any, cfg: PruneConfig, result: AuditResult) -> dict[str, str]:
    fn = getattr(adapter, "slim_outputs", None)
    if fn is None:
        return {}
    try:
        return dict(fn(cfg, result))
    except Exception as e:  # noqa: BLE001
        err.print(f"[yellow]warning:[/] could not write slimmed team files: {escape(str(e))}")
        return {}


# ---------------------------------------------------------------- init / discover


OUTPUT_FIELD = {"crewai": "raw", "openai_agents": "final_output", "langgraph": "answer", "python": "answer"}
"""The output field ``prune init`` scores for each adapter: CrewAI and the Agents SDK have fixed output
shapes; for LangGraph and plain Python it is a key of the user's own state or return value."""


def _detect_framework(root: Path) -> str:
    text = ""
    for p in list(root.glob("*.py"))[:200] + list(root.glob("*/*.py"))[:400]:
        try:
            text += p.read_text(encoding="utf-8", errors="ignore")[:20000]
        except OSError:
            continue
    for marker, name in (("langgraph", "langgraph"), ("crewai", "crewai"), ("from agents import", "openai_agents")):
        if marker in text:
            return name
    for f in ("requirements.txt", "pyproject.toml"):
        p = root / f
        if p.exists():
            t = p.read_text(encoding="utf-8", errors="ignore").lower()
            for marker, name in (("langgraph", "langgraph"), ("crewai", "crewai"), ("openai-agents", "openai_agents")):
                if marker in t:
                    return name
    return "python"


TODO_MESSAGE = ("evals/tasks.jsonl still has TODO placeholders. Replace them with real examples, or build "
                "tasks from traces: prune dataset import traces.json --from langsmith")
NO_TARGET_MESSAGE = ("Couldn't find your workflow. Set workflow.target in prune.yaml to the function that builds "
                     "your team, e.g. graph:build_graph")
PLACEHOLDER_TARGET = "my_app.team:build"


def _todo_tasks(keys: list[str]) -> list[Task]:
    from prune_cli.init_scan import TODO_VALUE

    return [Task(id=f"t{i}", input={k: TODO_VALUE for k in keys}, expected="TODO") for i in (1, 2, 3)]


def _reject_todo_tasks(tasks: list[Task]) -> None:
    """Stop before any model call while the task file still holds ``prune init`` placeholders."""
    for t in tasks:
        if "TODO" in json.dumps(t.input, ensure_ascii=False, default=str) or \
                "TODO" in json.dumps(t.expected, ensure_ascii=False, default=str):
            raise _fail(TODO_MESSAGE)


def _sample_outputs(cfg: PruneConfig, cfg_path: Path, sample: int) -> tuple[list[Any], Any]:
    """Outputs of the full team: from the latest screen when ``sample`` is 0, else ``sample`` new runs."""
    if sample <= 0:
        latest = cfg.resolve(cfg.output.dir) / LATEST / "screen_inputs.jsonl"
        if not latest.exists():
            raise _fail("no sample outputs yet: run prune screen (or prune quick) first, or pass --sample N to run "
                        "your team on N tasks")
        rows = [json.loads(x) for x in latest.read_text(encoding="utf-8").splitlines() if x.strip()]
        return [r.get("output") for r in rows], rows[0].get("input") if rows else None
    from prune_core.engine import Audit
    from prune_core.models import Variant

    bare = cfg.model_copy(update={"scoring": cfg.scoring.model_copy(update={
        "mode": "equivalence", "quality": [], "constraints": []})})
    store = _store(cfg)
    try:
        tasks = _tasks(cfg, store)[:sample]
        _reject_todo_tasks(tasks)
        adapter, target = _adapter_and_target(cfg)
        audit = Audit(config=bare, adapter=adapter, target=target, tasks=tasks, store=store, resume=True)

        async def go() -> None:
            audit._semaphore = asyncio.Semaphore(cfg.experiment.concurrency)
            await audit._ensure(frozenset(), 1, [t.id for t in tasks], "sample runs")

        asyncio.run(go())
        trials = [t for t in audit._trials(Variant.of()) if t.error is None]
    finally:
        store.close()
    return [t.output for t in trials], tasks[0].input if tasks else None


def _suggest_scorer(cfg_path: Path, sample: int) -> None:
    from prune_cli.scorer_help import output_shape, write_suggestion

    if not cfg_path.exists():
        raise _fail(f"{cfg_path} not found: run prune init first")
    cfg = _load(cfg_path)
    outputs, sample_input = _sample_outputs(cfg, cfg_path, sample)
    adapter, target = _adapter_and_target(cfg)
    try:
        wf = adapter.discover(target)
        roles, name = [(a.id, a.role) for a in wf.agents], wf.name
    except Exception:  # noqa: BLE001 - the user's code; the suggestion still works without roles
        roles, name = [], "your team"
    shape = output_shape(outputs)
    written = write_suggestion(cfg_path, shape, outputs, name, roles, sample_input)
    console.print(f"{len(outputs)} sample outputs look like [bold]{shape}[/]. Added a commented scorer suggestion to "
                  + ", ".join(escape(_show(p)) for p in written) + ". Uncomment it to use it.")


def _with_target_notes(text: str, others: list[str], field_note: bool) -> str:
    lines = text.split("\n")
    out = []
    for line in lines:
        out.append(line)
        if line.lstrip().startswith("target:") and others:
            indent = line[: len(line) - len(line.lstrip())]
            out.append(f"{indent}# other candidates Prune found:")
            out.extend(f"{indent}#   target: \"{o}\"" for o in others)
        if field_note and line.lstrip().startswith("field:"):
            out[-1] = line.split("#")[0].rstrip() + "   # check: the state key that holds the final answer"
    return "\n".join(out)


@app.command()
def init(
    path: Path = typer.Option(Path("."), "--dir", help="Project folder."),
    adapter: str | None = typer.Option(None, help="Force an adapter: langgraph, crewai, openai_agents, python."),
    target: str | None = typer.Option(None, help="Import path of your workflow factory (default: found by "
                                                 "scanning your code)."),
    force: bool = typer.Option(False, help="Overwrite existing files."),
    suggest_scorer: bool = typer.Option(False, "--suggest-scorer", help="Look at sample outputs and add a "
                                        "commented scorer suggestion to an existing prune.yaml."),
    sample: int = typer.Option(0, "--sample", help="With --suggest-scorer: run the full team on this many "
                               "tasks to get sample outputs (default: use the latest screen, free)."),
) -> None:
    """Detect the framework and team, write a commented prune.yaml and a starter evals/tasks.jsonl."""
    from prune_cli.init_scan import find_targets, langgraph_io_keys, pick_output_field

    if suggest_scorer:
        _suggest_scorer(path / "prune.yaml", sample)
        return
    path.mkdir(parents=True, exist_ok=True)
    framework = adapter or _detect_framework(path)
    cfg_path = path / "prune.yaml"
    if cfg_path.exists() and not force:
        raise _fail(f"{cfg_path} already exists (use --force to overwrite)")
    console.print(f"Detected framework: [bold]{framework}[/]")
    others: list[str] = []
    if target is None:
        found = find_targets(path, framework) if framework != "python" else []
        if found:
            target, others = found[0], found[1:]
            console.print(f"Found your team: [bold]{escape(target)}[/]"
                          + (f" (and {len(others)} other candidate(s), listed in prune.yaml)" if others else ""))
        else:
            target = PLACEHOLDER_TARGET
            if framework != "python":
                console.print(f"[yellow]{NO_TARGET_MESSAGE}[/]")
    agents_block = ""
    if framework == "python":
        agents_block = ("  agents:                    # the python adapter needs your agents, in run order\n"
                        "    - {id: manager, role: \"plans the work\"}\n"
                        "    - {id: researcher, role: \"finds facts\"}\n"
                        "    - {id: writer, role: \"writes the answer\"}\n")
    field = OUTPUT_FIELD.get(framework, "answer")
    field_note = False
    input_keys = ["question"]
    loaded = None
    if target != PLACEHOLDER_TARGET:
        from prune_core.adapters import load_target

        base = str(path.resolve())
        if base not in sys.path:
            sys.path.insert(0, base)
        try:
            loaded = load_target(target)
        except Exception as e:  # noqa: BLE001 - the user's code; report and carry on
            err.print(f"[yellow]Could not import {escape(target)}:[/] {escape(f'{type(e).__name__}: {e}')}")
    if framework == "langgraph":
        field_note = True
        if loaded is not None:
            try:
                ins, outs = langgraph_io_keys(loaded)
                field, field_note = pick_output_field(outs)
                # One shared state lists the answer as an input too; the graph produces it.
                input_keys = [k for k in ins if k != field] or ins or input_keys
            except Exception as e:  # noqa: BLE001
                err.print(f"[yellow]Could not read the graph's state keys:[/] {escape(str(e))}")
    text = DEFAULT_CONFIG_TEMPLATE.format(adapter=framework, target=target, field=field, agents_block=agents_block)
    cfg_path.write_text(_with_target_notes(text, others, field_note), encoding="utf-8")
    tasks_path = path / "evals" / "tasks.jsonl"
    if not tasks_path.exists() or force:
        if framework == "python":
            write_jsonl([
                Task(id="t1", input={"question": "How do I reset my password?"},
                     expected="reset link", tags=("account",)),
                Task(id="t2", input={"question": "Can I get a refund after 30 days?"},
                     expected="no", tags=("refund",)),
                Task(id="t3", input={"question": "Where is my order #1234?"},
                     expected="shipped", tags=("shipping",)),
            ], tasks_path)
            body = tasks_path.read_text(encoding="utf-8")
            tasks_path.write_text("// Sample tasks from prune init: replace them with examples from your own app.\n"
                                  + body, encoding="utf-8")
        else:
            keys = {"crewai": ["topic"], "openai_agents": ["input"]}.get(framework, input_keys)
            write_jsonl(_todo_tasks(keys), tasks_path)
    console.print(f"Wrote {escape(str(cfg_path))} and {escape(str(tasks_path))}.")
    if loaded is not None:
        try:
            _print_discovery(load_config(cfg_path))
        except (Exception, typer.Exit) as e:  # noqa: BLE001
            if not isinstance(e, typer.Exit):
                err.print(f"[yellow]Could not list the agents yet:[/] {escape(str(e))}")
    console.print("Next steps:\n"
                  "  1. Check the target. [bold]prune discover[/] shows your agents.\n"
                  "  2. Have traces? Start with [bold]prune quick --traces traces.json --from langsmith[/]: dead "
                  "agents for free, then a screen that needs no test set.\n"
                  "  No traces? Replace the TODO tasks in evals/tasks.jsonl, then run [bold]prune screen[/] (inputs "
                  "only) or [bold]prune audit --dry-run[/] (with expected answers).")


@app.command()
def discover(config: Path = CONFIG_OPT) -> None:
    """Print the agents and edges Prune sees, and which are removable."""
    _print_discovery(_load(config))


def _print_discovery(cfg: PruneConfig) -> None:
    adapter, target = _adapter_and_target(cfg)
    from prune_core.engine import Audit

    store = _store(cfg)
    try:
        audit = Audit(config=cfg, adapter=adapter, target=target, tasks=[], store=store)
        try:
            wf = audit.discover()
        except Exception as e:  # noqa: BLE001
            raise _fail(f"could not discover the workflow: {e}") from e
        table = Table(title=f"{wf.name} ({wf.framework})", title_justify="left")
        for col in ("Agent", "Role", "Model", "Removable", "Reason"):
            table.add_column(col)
        for a in wf.agents:
            reasons = audit.removal_reasons(frozenset({a.id}))
            table.add_row(escape(a.id + (" (entry)" if a.id == wf.entry else "")), escape(a.role or ""),
                          escape(a.model or ""), "[red]no[/]" if reasons else "[green]yes[/]",
                          escape("; ".join(reasons)))
        console.print(table)
        console.print("Edges: " + escape(", ".join(f"{a} -> {b}" for a, b in wf.edges)))
    finally:
        store.close()


# ---------------------------------------------------------------- audit


DRAFT_SOURCE = "full_team_draft"


def _check_drafts(tasks: list[Task], accept: bool) -> str | None:
    """Refuse a task file of unchecked ``prune promote`` drafts; the warning to report when accepted."""
    drafts = sum(t.expected_source == DRAFT_SOURCE for t in tasks)
    if not drafts:
        return None
    if drafts == len(tasks) and not accept:
        raise _fail("every task's expected answer is an unchecked draft from prune promote (the full team's own "
                    "answer). Check and fix them, or pass --accept-drafts to audit against them anyway.")
    return (f"{drafts} of {len(tasks)} tasks use the full team's own answer as the expected answer (unchecked drafts"
            + (", --accept-drafts" if drafts == len(tasks) else "") + "): verdicts measure agreement with the "
            "full team, not correctness.")


def _run_audit(cfg: PruneConfig, *, resume: bool, budget: float | None, quick: bool = False,
               show_progress: bool = True, trace_idle: dict[str, str] | None = None,
               accept_drafts: bool = False) -> tuple[AuditResult, Any]:
    from prune_core.engine import Audit

    store = _store(cfg)
    try:
        tasks = _tasks(cfg, store)
        _reject_todo_tasks(tasks)
        draft_note = _check_drafts(tasks, accept_drafts)
        adapter, target = _adapter_and_target(cfg)
    except BaseException:
        store.close()
        raise
    prog, cb = _progress()
    audit = Audit(config=cfg, adapter=adapter, target=target, tasks=tasks, store=store,
                  progress=cb if show_progress else None, resume=resume, budget_usd=budget, quick=quick,
                  trace_idle=dict(trace_idle or {}))
    if show_progress and not quick:
        console.print(final_check_line(len(audit.tasks), len(audit.holdout_tasks), audit.holdout_needed,
                                       cfg.experiment.equivalence_margin))
    try:
        with prog:
            result = asyncio.run(audit.run())
    finally:
        store.close()
    if draft_note:
        result = result.model_copy(update={"warnings": [*result.warnings, draft_note]})
    return result, adapter


@app.command()
def audit(
    config: Path = CONFIG_OPT,
    dry_run: bool = typer.Option(False, "--dry-run", help="Print planned runs and estimated cost, then exit."),
    resume: bool = typer.Option(False, "--resume", help="Skip trials already stored for this config."),
    accept_drafts: bool = typer.Option(False, "--accept-drafts",
                                       help="Audit a task file of unchecked prune promote drafts."),
    budget: float | None = typer.Option(None, "--budget", help="Override experiment.budget_usd."),
    out: Path | None = typer.Option(None, "--out", help="Output folder (default: output.dir/<timestamp>)."),
    traces_file: Path | None = typer.Option(None, "--traces", help="Trace export to check for dead agents "
                                            "first; they are reported as never ran and not tested."),
    trace_source: str | None = typer.Option(None, "--from", help="Format of --traces: langsmith, otel, opik."),
) -> None:
    """Run the full experiment plan and write outputs."""
    cfg = _load(config)
    if traces_file is not None and trace_source is None:
        raise _fail("--traces needs --from langsmith, otel or opik")
    if dry_run:
        from prune_core.engine import Audit

        store = _store(cfg)
        try:
            tasks = _tasks(cfg, store)
            _reject_todo_tasks(tasks)
            adapter, target = _adapter_and_target(cfg)
            a = Audit(config=cfg, adapter=adapter, target=target, tasks=tasks, store=store, resume=True,
                      budget_usd=budget)
            plan = asyncio.run(a.plan())
        finally:
            store.close()
        held = f" + {plan.n_holdout} held out for the final check" if plan.n_holdout else ""
        console.print(f"Tasks: {plan.n_tasks} for the search{held} · removable agents: {len(plan.removable)} "
                      f"({', '.join(plan.removable) or 'none'})")
        console.print(final_check_line(plan.n_total, plan.n_holdout, plan.holdout_needed, plan.margin))
        ev = evidence_line(plan.n_tasks, plan.detectable_drop, plan.margin)
        if ev:
            console.print(ev)
        if plan.removable:
            console.print(f"Each agent's verdict uses a {plan.per_agent_confidence:.1%} range so the audit as a whole "
                          f"is {cfg.experiment.confidence:.0%}.")
        for agent, reasons in plan.not_removable.items():
            console.print(f"  not removable: {escape(agent)} — {escape('; '.join(reasons))}")
        console.print(f"Planned runs: {plan.min_runs} minimum, up to {plan.max_runs} "
                      f"(baseline {plan.baseline_runs}, leave-one-out {plan.leave_one_out_runs}, adaptive ≤"
                      f"{plan.max_adaptive_runs}, combinations ≤{plan.max_combination_runs}, "
                      f"validation ≤{plan.max_validation_runs}"
                      + (f", cheaper models ≤{plan.downgrade_runs + plan.max_downgrade_adaptive_runs}"
                         if plan.downgrade_runs else "")
                      + f"); {plan.cached_runs} already stored")
        if plan.max_early_saved_runs:
            console.print(f"Early stopping can save up to {plan.max_early_saved_runs} leave-one-out runs: an agent "
                          "that clearly matters stops after the first quarter of tasks.")
        rng = plan.cost_range()
        if rng is None:
            console.print("Estimated cost: unknown (model prices unknown)")
        else:
            console.print(f"Estimated cost: ${rng[0]:.4f} – ${rng[1]:.4f} "
                          f"(budget ${budget or cfg.experiment.budget_usd:.2f})")
        raise typer.Exit(EXIT_OK)
    trace_rep = None
    idle: dict[str, str] = {}
    if traces_file is not None and trace_source is not None:
        trace_rep = _trace_report(cfg, traces_file, trace_source, DEFAULT_MIN_RUNS)
        for stat in trace_rep.dead:
            idle[stat.agent_id] = (f"made no call in {trace_rep.n_runs} of {trace_rep.n_runs} runs in "
                                   f"{traces_file.name} ({stat.note}), so removing it was not tested. Check the "
                                   "routing before deleting it")
        if idle:
            console.print(f"From the traces: {escape(', '.join(idle))} never ran; skipping their removal tests.")
    result, adapter = _run_audit(cfg, resume=resume, budget=budget, trace_idle=idle, accept_drafts=accept_drafts)
    out_dir = out or _out_dir(cfg)
    paths = write_outputs(result, out_dir, list(cfg.output.formats), _slim_outputs(adapter, cfg, result))
    if trace_rep is not None:
        write_trace_outputs(trace_rep, out_dir)
    print_summary(result)
    console.print(f"Reports written to [bold]{escape(_show(out_dir))}[/]: " + ", ".join(p.name for p in paths.values()))
    if out is None:
        latest = _copy_to_latest(cfg, out_dir)
        console.print(f"Latest run: [bold]{escape(_show(latest / 'report.html'))}[/]")
    _exit_if_baseline_failed(result)
    if result.stopped_by_budget:
        err.print("[yellow]The budget stopped the audit. Re-run with --resume and a higher --budget.[/]")
        raise typer.Exit(EXIT_BUDGET)


# ---------------------------------------------------------------- traces


def _trace_report(cfg: PruneConfig, file: Path, source: str, min_runs: int) -> TraceReport:
    """Expected agents from the team definition, invoked agents from the trace file."""
    adapter, target = _adapter_and_target(cfg)
    try:
        wf = adapter.discover(target)
    except Exception as e:  # noqa: BLE001 - the user's code
        raise _fail(f"could not discover the workflow: {e}") from e
    match = AgentMatcher(wf.agent_ids, dict(cfg.traces.agent_aliases))
    try:
        runs = read_runs(source, file, match)
    except DatasetError as e:
        raise _fail(str(e)) from e
    if not runs:
        raise _fail(f"{file}: no runs found in this {source} export")
    return summarise(runs, wf.agent_ids, workflow=wf.name, framework=wf.framework, source=source,
                     file=file.name, min_runs=min_runs)


TRACE_COLOURS = {TraceStatus.DEAD: "bold red", TraceStatus.RARE: "yellow", TraceStatus.ERRORS: "red",
                 TraceStatus.EMPTY: "yellow", TraceStatus.OK: "green", TraceStatus.UNKNOWN: "dim"}


def print_trace_summary(rep: TraceReport, out: Console = console) -> None:
    """Rich table of agents with their trace status, then one line per dead agent."""
    table = Table(title=f"Prune traces: {escape(rep.workflow)} ({rep.n_runs} runs)", title_justify="left")
    _agent_col(table, [a.agent_id for a in rep.agents])
    for col, just in (("Status", "left"), ("Runs called", "right"), ("Errors", "right"),
                      ("Empty", "right"), ("Token share", "right")):
        table.add_column(col, justify=just)  # type: ignore[arg-type]
    for a in rep.agents:
        table.add_row(escape(a.agent_id), f"[{TRACE_COLOURS[a.status]}]{STATUS_LABEL[a.status]}[/]",
                      f"{a.runs_called} / {rep.n_runs}", str(a.runs_errored), str(a.runs_empty),
                      "n/a" if a.token_share is None else f"{a.token_share:.0%}")
    out.print(table)
    if rep.n_runs < rep.min_runs:
        out.print(f"[yellow]Only {rep.n_runs} runs: Prune needs at least {rep.min_runs} (--min-runs) to call an "
                  "agent dead or rare, so every status is 'not enough traces'.[/]")
    for a in rep.dead:
        out.print(f"[bold red]dead:[/] {escape(dead_line(a, rep.n_runs))}")
    for a in rep.agents:
        if a.status is not TraceStatus.DEAD and a.runs_routed_not_run:
            out.print(f"[yellow]note:[/] {escape(a.agent_id)}: {escape(a.note)}")
    if rep.unmatched_names:
        out.print("[dim]Names in the traces that match no agent: " + escape(", ".join(rep.unmatched_names))
                  + " (map them with traces.agent_aliases in prune.yaml)[/]")
    out.print(NO_CHARGE)


@app.command()
def traces(
    file: Path = typer.Argument(..., help="Trace export: JSON or JSONL."),
    source: str = typer.Option(..., "--from", help="langsmith, otel or opik."),
    config: Path = CONFIG_OPT,
    min_runs: int = typer.Option(DEFAULT_MIN_RUNS, "--min-runs", help="Runs needed before an agent is "
                                                                     "called dead or rare."),
    fail_on_idle: bool = typer.Option(False, "--fail-on-idle", help="Exit 3 when any agent is dead (for CI "
                                                                   "and cron)."),
    out: Path | None = typer.Option(None, "--out", help="Output folder (default: output.dir/traces/<timestamp>)."),
) -> None:
    """Find agents that never run, from exported traces. Free: no model calls, no eval set."""
    cfg = _load(config)
    rep = _trace_report(cfg, file, source, min_runs)
    out_dir = out or cfg.resolve(cfg.output.dir) / "traces" / datetime.now().strftime("%Y%m%d-%H%M%S")
    paths = write_trace_outputs(rep, out_dir)
    print_trace_summary(rep)
    console.print(f"Written to [bold]{escape(_show(out_dir))}[/]: " + ", ".join(p.name for p in paths.values()))
    if out is None:
        import shutil

        latest = cfg.resolve(cfg.output.dir) / LATEST
        latest.mkdir(parents=True, exist_ok=True)
        for p in paths.values():
            shutil.copyfile(p, latest / p.name)
    if fail_on_idle and rep.dead:
        raise typer.Exit(EXIT_CHECK)


@app.command()
def report(
    results: Path = typer.Argument(..., help="A results.json file."),
    out: Path | None = typer.Option(None, "--out", help="Output folder (default: next to results.json)."),
    formats: str = typer.Option("md,html", help="Comma-separated formats: md, html, json."),
) -> None:
    """Re-render reports from a results file."""
    try:
        result = load_results(results)
    except (OSError, ValueError) as e:
        raise _fail(f"cannot read {results}: {e}") from e
    out_dir = out or results.parent
    paths = write_outputs(result, out_dir, [f.strip() for f in formats.split(",") if f.strip()])
    print_summary(result)
    console.print("Wrote " + ", ".join(str(p) for p in paths.values()))


@app.command()
def diff(
    old: Path = typer.Argument(..., help="Older results.json"),
    new: Path = typer.Argument(..., help="Newer results.json"),
    as_json: bool = typer.Option(False, "--json", help="Print JSON instead of Markdown."),
) -> None:
    """Compare two audits."""
    try:
        d = diff_results(load_results(old), load_results(new))
    except (OSError, ValueError) as e:
        raise _fail(str(e)) from e
    if as_json:
        console.print_json(json.dumps(d))
    else:
        console.print(render_diff_markdown(d), markup=False)


@app.command()
def check(
    config: Path = CONFIG_OPT,
    max_cost_increase: str = typer.Option("10%", "--max-cost-increase",
                                          help="Fail when baseline cost per task rose more than this."),
    min_saving: str = typer.Option("10%", "--min-saving",
                                   help="Fail when an agent is safe_to_cut with a saving above this."),
    baseline: Path | None = typer.Option(None, "--baseline", help="results.json of the last accepted audit."),
    budget: float | None = typer.Option(None, "--budget", help="Override experiment.budget_usd."),
    summary: Path | None = typer.Option(None, "--summary", help="Write a Markdown summary (for PR comments)."),
    out: Path | None = typer.Option(None, "--out", help="Output folder for reports."),
) -> None:
    """CI mode: run a quick audit and exit 3 if something should be acted on."""
    cfg = _load(config)
    max_inc, min_sav = _parse_pct(max_cost_increase), _parse_pct(min_saving)
    result, adapter = _run_audit(cfg, resume=True, budget=budget, quick=True, show_progress=False)
    out_dir = out or _out_dir(cfg)
    write_outputs(result, out_dir, list(cfg.output.formats))
    problems: list[str] = []
    for f in result.findings:
        s = saving_of(f)
        if f.verdict.is_cuttable and s is not None and s > min_sav:
            problems.append(f"`{f.agent_id}` is {f.verdict.value} with a {s:.1f}% saving")
    cost_change = None
    if baseline is not None:
        try:
            old = load_results(baseline)
        except (OSError, ValueError) as e:
            raise _fail(f"cannot read baseline {baseline}: {e}") from e
        d = diff_results(old, result)["baseline"]
        cost_change = d["cost_change_pct"] if result.baseline.cost_known else d["token_change_pct"]
        if cost_change is not None and cost_change > max_inc:
            problems.append(f"cost per task rose {cost_change:.1f}% (limit {max_inc:.1f}%)")
    md = check_summary_markdown(result, problems, cost_change)
    if summary is not None:
        summary.parent.mkdir(parents=True, exist_ok=True)
        summary.write_text(md, encoding="utf-8")
    print_summary(result)
    for p in problems:
        console.print(f"[bold red]action:[/] {escape(p)}", markup=True)
    console.print(f"Reports written to {escape(str(out_dir))}")
    _exit_if_baseline_failed(result)
    if result.stopped_by_budget:
        raise typer.Exit(EXIT_BUDGET)
    raise typer.Exit(EXIT_CHECK if problems else EXIT_OK)


def check_summary_markdown(result: AuditResult, problems: list[str], cost_change: float | None) -> str:
    """Markdown posted as the pull request comment."""
    unit = "Cost" if result.baseline.cost_known else "Token"
    lines = ["<!-- prune-check -->", f"## Prune check: {result.workflow.name}", ""]
    if problems:
        lines += ["**Something to act on:**", ""] + [f"- {p}" for p in problems] + [""]
    else:
        lines += ["No agent can be cut and cost is within limits. ✅", ""]
    if cost_change is not None:
        lines.append(f"Baseline {unit.lower()} per task changed {cost_change:+.1f}% against the last audit.\n")
    base_q = result.baseline.quality_mean
    lines += [f"Baseline quality {base_q:.3f}.", "",
              f"| Agent | Verdict | Quality without it | Change [CI] | {unit} saving | Saves per 1,000 tasks | Share |",
              "|---|---|---|---|---|---|---|"]
    for f in result.findings:
        s = saving_of(f)
        k = saved_per_1k(result, s)
        q = "n/a" if f.quality_delta is None else f"{base_q + f.quality_delta.point:.3f}"
        lines.append(f"| {f.agent_id} | {VERDICT_LABEL[f.verdict]} | {q} | {fmt_ci(f.quality_delta)} | "
                     f"{'n/a' if s is None else f'{s:.1f}%'} | {'n/a' if k is None else f'${k:.2f}'} | "
                     f"{f.cost_share:.0%} |")
    lines += ["", f"_{spend_line(result)} · prune {result.prune_version}_"]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- calibrate


@app.command()
def calibrate(
    config: Path = CONFIG_OPT,
    samples: int = typer.Option(10, help="How many judge decisions to review."),
    interactive: bool = typer.Option(False, "--interactive", help="Compare blind pairs of outputs from the last "
                                     "audit yourself; Prune reports how often the judge agrees."),
    pairs: int = typer.Option(15, "--pairs", help="With --interactive: how many pairs (10 to 20 is enough)."),
    labels: Path | None = typer.Option(None, "--labels", help="With --interactive: read your answers (1, 2 or "
                                       "same, one per line) from a file instead of asking."),
) -> None:
    """Check the LLM judge against your own judgement on 10 samples."""
    from prune_core.engine import Audit
    from prune_core.models import Variant
    from prune_core.scoring.judge import CalibrationResult, LLMJudgeScorer, save_calibration

    cfg = _load(config)
    if interactive:
        _calibrate_pairs(cfg, pairs, labels)
        return
    adapter, target = _adapter_and_target(cfg)
    store = _store(cfg)
    try:
        tasks = _tasks(cfg, store)[:samples]
        audit = Audit(config=cfg, adapter=adapter, target=target, tasks=tasks, store=store, resume=True)
        judges = [s for s in audit.quality_scorers + audit.constraint_scorers if isinstance(s, LLMJudgeScorer)]
        if not judges:
            raise _fail("no llm_judge or reference_similarity scorer in prune.yaml: nothing to calibrate")

        async def go() -> None:
            audit._semaphore = asyncio.Semaphore(cfg.experiment.concurrency)
            await audit._ensure(frozenset(), 1, [t.id for t in tasks], "calibration runs")

        asyncio.run(go())
        trials = {t.task_id: t for t in audit._trials(Variant.of()) if t.repeat_index == 0}
        agreed = total = 0
        for task in tasks:
            trial = trials.get(task.id)
            if trial is None or trial.error is not None:
                continue
            judge = judges[0]
            s = judge.score(task, trial.output)
            reason = judge.judge.decisions[-1]["reason"] if judge.judge.decisions else ""
            console.rule(f"Task {task.id}")
            console.print(f"[bold]Input:[/] {escape(json.dumps(task.input, ensure_ascii=False)[:400])}", markup=True)
            console.print(f"[bold]Output:[/] {escape(json.dumps(trial.output, ensure_ascii=False, default=str)[:600])}",
                          markup=True)
            if task.expected is not None:
                console.print(f"[bold]Expected:[/] {escape(json.dumps(task.expected, ensure_ascii=False)[:300])}")
            console.print(f"[bold]Judge ({escape(judge.name)}):[/] score {s:.2f} — {escape(str(reason))}")
            ok = typer.confirm("Do you agree with the judge?", default=True)
            agreed += int(ok)
            total += 1
        if total == 0:
            raise _fail("no successful runs to calibrate on")
        res = CalibrationResult(agreed=agreed, total=total)
        save_calibration(audit.calibration_path(), res)
        colour = "green" if res.rate >= 0.8 else "red"
        console.print(f"Agreement: [{colour}]{res.rate:.0%}[/] ({agreed}/{total}). Saved to {audit.calibration_path()}")
        if res.rate < 0.8:
            console.print("[yellow]Under 80%: refine the rubric before trusting llm_judge verdicts.[/]")
    finally:
        store.close()


def _calibrate_pairs(cfg: PruneConfig, n: int, labels_file: Path | None) -> None:
    from prune_core.engine import Audit
    from prune_core.scoring.judge import CalibrationResult, LLMJudgeScorer, save_calibration

    from prune_cli.calibrate_pairs import CHOICES, build_pairs, judge_pick, read_labels

    adapter, target = _adapter_and_target(cfg)
    store = _store(cfg)
    try:
        tasks = _tasks(cfg, store)
        audit = Audit(config=cfg, adapter=adapter, target=target, tasks=tasks, store=store, resume=True)
        judges = [s for s in audit.quality_scorers if isinstance(s, LLMJudgeScorer)]
        if not judges:
            raise _fail("no llm_judge or reference_similarity scorer in prune.yaml: nothing to calibrate")
        names = sorted({x for a in audit.discover().agents for x in (a.id, a.name) if x})
        built = build_pairs(store.trials(audit.config_hash), {t.id: t for t in tasks}, n, cfg.experiment.seed, names)
        if not built:
            raise _fail("no output pairs to compare: run prune audit first (pairs come from its stored runs)")
        answers = read_labels(labels_file) if labels_file is not None else None
        judge = judges[0]
        agreed = total = 0
        log = []
        for i, (pair, raw1, raw2) in enumerate(built):
            task = audit._tasks[pair.task_id]
            console.rule(f"Pair {i + 1} of {len(built)}")
            for label, value, limit in (("Request", pair.request, 400), ("Output 1", pair.first, 600),
                                        ("Output 2", pair.second, 600)):
                console.print(f"[bold]{label}:[/] {escape(json.dumps(value, ensure_ascii=False, default=str)[:limit])}")
            if answers is not None:
                if i >= len(answers):
                    break
                mine = answers[i]
            else:
                mine = ""
                while mine not in CHOICES:
                    mine = str(typer.prompt("Which is better? 1, 2 or same")).strip().lower()
            theirs = judge_pick(judge.score(task, raw1), judge.score(task, raw2))
            agreed += int(mine == theirs)
            total += 1
            log.append({"task_id": pair.task_id, "you": mine, "judge": theirs})
        if total == 0:
            raise _fail("no answers given")
        res = CalibrationResult(agreed=agreed, total=total)
        save_calibration(audit.calibration_path(), res)
        labels_path = audit.calibration_path().with_name("calibration_labels.jsonl")
        labels_path.write_text("".join(json.dumps(r) + "\n" for r in log), encoding="utf-8")
        colour = "green" if res.rate >= 0.8 else "red"
        console.print(f"The judge agreed with you on [{colour}]{res.rate:.0%}[/] of pairs ({agreed}/{total}). "
                      f"Saved to {escape(_show(audit.calibration_path()))} and {escape(_show(labels_path))}.")
        if res.rate < 0.8:
            console.print("[yellow]Under 80%: fix the rubric before trusting llm_judge verdicts.[/]")
    finally:
        store.close()


# ---------------------------------------------------------------- dataset


@dataset_app.command("import")
def dataset_import(
    file: Path = typer.Argument(..., help="Exported traces or dataset."),
    source: str = typer.Option(..., "--from", help="langsmith | otel | opik"),
    config: Path = CONFIG_OPT,
    out: Path = typer.Option(Path(".prune/imported/tasks.jsonl"), help="Where to write the imported tasks."),
) -> None:
    """Turn exported traces into tasks and fixtures."""
    from prune_core.datasets.importers import import_file

    if source not in ("langsmith", "otel", "opik"):
        raise _fail("--from must be langsmith, otel or opik")
    try:
        imported = import_file(source, file)
    except (OSError, ValueError, DatasetError) as e:
        raise _fail(f"{file}: {e}") from e
    write_jsonl(imported.tasks, out)
    n_fix = 0
    if config.exists():
        cfg = _load(config)
        store = _store(cfg)
        try:
            for key, value in imported.fixtures.items():
                store.put_fixture(key, value)
                n_fix += 1
        finally:
            store.close()
    else:
        fx = out.with_name("fixtures.json")
        fx.write_text(json.dumps([{"task_id": k.task_id, "tool_name": k.tool_name, "args_hash": k.args_hash,
                                   "result": v} for k, v in imported.fixtures.items()], default=str))
        n_fix = len(imported.fixtures)
    console.print(f"Imported {len(imported.tasks)} tasks and {n_fix} tool fixtures into {out}")


@dataset_app.command("build")
def dataset_build(
    size: int = typer.Option(50, "--size", help="Number of tasks to sample."),
    source: Path = typer.Option(Path(".prune/imported/tasks.jsonl"), "--source", help="Imported tasks."),
    out: Path = typer.Option(Path("evals/tasks.jsonl"), "--out", help="Task file to write."),
    by: str = typer.Option("tag", "--by", help="Stratify by 'tag' or 'agent' (first agent that handled it)."),
    seed: int = typer.Option(42, help="Sampling seed."),
) -> None:
    """Sample a reviewable task file from imported traces."""
    try:
        tasks = load_jsonl(source)
    except DatasetError as e:
        raise _fail(str(e)) from e

    def key(t: Task) -> str:
        if by == "agent":
            return str((t.input or {}).get("_first_agent") or (t.tags[0] if t.tags else "unknown"))
        return t.tags[0] if t.tags else "untagged"

    chosen = sample_tasks(tasks, size, seed, key)
    write_jsonl(chosen, out)
    console.print(f"Wrote {len(chosen)} tasks to {out}. Review and edit them before auditing.")


# ---------------------------------------------------------------- hosted


def _credentials_path() -> Path:
    return Path(os.environ.get("PRUNE_HOME") or (Path.home() / ".prune")) / "credentials.json"


NO_HOSTED_APP = ("The hosted app isn't available yet. "
                 "Follow https://github.com/Vijayesvar/prune/issues/2 for news.")
"""There is no default API URL: the hosted app is planned, not live, so ``login`` and ``push`` take the
URL only from ``--api-url`` or ``PRUNE_API_URL`` and never guess one."""


@app.command()
def login(
    api_key: str | None = typer.Option(None, "--api-key", help="Project API key from the hosted app."),
    api_url: str | None = typer.Option(None, "--api-url", envvar="PRUNE_API_URL",
                                       help="Hosted API base URL (no default)."),
) -> None:
    """Save a hosted-app API key for `prune push` (hosted app planned, not available yet)."""
    if not api_url:
        raise _fail(NO_HOSTED_APP)
    key = api_key or typer.prompt("API key", hide_input=True)
    if not key.startswith("prn_"):
        raise _fail("that does not look like a Prune API key (they start with prn_)")
    path = _credentials_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"api_key": key, "api_url": api_url.rstrip("/")}))
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    console.print(f"Saved credentials for {api_url} to {path}")


def _credentials() -> tuple[str, str]:
    key = os.environ.get("PRUNE_API_KEY")
    url = os.environ.get("PRUNE_API_URL")
    p = _credentials_path()
    if p.exists():
        data = json.loads(p.read_text())
        key = key or data.get("api_key")
        url = url or data.get("api_url")
    if not url:
        raise _fail(NO_HOSTED_APP)
    if not key:
        raise _fail("not logged in: run `prune login` or set PRUNE_API_KEY")
    return key, url.rstrip("/")


@app.command()
def push(
    results: Path | None = typer.Argument(
        None, help="results.json or screen.json to upload (default: the latest audit)."),
    config: Path = CONFIG_OPT,
    share_examples: bool = typer.Option(False, "--share-examples",
                                        help="Send task inputs and outputs instead of hashes."),
    source: str = typer.Option("cli", help="cli or action"),
    commit: str | None = typer.Option(None, help="Commit SHA to attach."),
) -> None:
    """Send audit or screen results to the hosted app."""
    import httpx

    key, url = _credentials()
    results = results or _default_results(config)
    if _is_screen(results):
        _push_screen(results, key, url, source, commit)
        return
    try:
        result = load_results(results)
    except (OSError, ValueError) as e:
        raise _fail(f"cannot read {results}: {e}") from e
    if not share_examples:
        result = hash_examples(result)
    html = render_html(result)
    payload = {"results": json.loads(result.model_dump_json()), "report_html": html, "source": source,
               "commit_sha": commit or os.environ.get("GITHUB_SHA")}
    try:
        resp = httpx.post(f"{url}/v1/audits", json=payload, headers={"Authorization": f"Bearer {key}"},
                          timeout=60)
    except httpx.HTTPError as e:
        raise _fail(f"could not reach {url}: {e}") from e
    if resp.status_code >= 400:
        raise _fail(f"upload failed ({resp.status_code}): {resp.text[:300]}")
    data = resp.json()
    console.print(f"Uploaded audit {data.get('id')} for workflow {data.get('workflow_name', '')}"
                  + (f": {data['url']}" if data.get("url") else ""))


def _is_screen(path: Path) -> bool:
    """True for a ``screen.json`` written by ``prune screen`` or ``prune quick``."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and "input_source" in data and "baseline" not in data


def _push_screen(path: Path, key: str, url: str, source: str, commit: str | None) -> None:
    import httpx
    from prune_core.models import ScreenResult

    try:
        result = ScreenResult.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise _fail(f"cannot read {path}: {e}") from e
    payload = {"results": json.loads(result.model_dump_json()), "source": source,
               "commit_sha": commit or os.environ.get("GITHUB_SHA")}
    try:
        resp = httpx.post(f"{url}/v1/screens", json=payload, headers={"Authorization": f"Bearer {key}"},
                          timeout=60)
    except httpx.HTTPError as e:
        raise _fail(f"could not reach {url}: {e}") from e
    if resp.status_code >= 400:
        raise _fail(f"upload failed ({resp.status_code}): {resp.text[:300]}")
    data = resp.json()
    console.print(f"Uploaded screen {data.get('id')} for workflow {data.get('workflow_name', '')}")


# ---------------------------------------------------------------- pricing


@pricing_app.command("update")
def pricing_update(url: str | None = typer.Option(None, help="Override the pricing table URL.")) -> None:
    """Refresh the pricing table from the project's GitHub repository."""
    from prune_core.cost import DEFAULT_PRICING_URL, fetch_pricing

    try:
        path = fetch_pricing(url or DEFAULT_PRICING_URL)
    except Exception as e:  # noqa: BLE001
        raise _fail(f"could not update pricing: {e}") from e
    console.print(f"Pricing table saved to {path}")


@pricing_app.command("show")
def pricing_show(model: str | None = typer.Argument(None, help="Show one model.")) -> None:
    """Print the pricing table."""
    from prune_core.cost import Pricer

    p = Pricer()
    assert p.table is not None
    table = Table(title=f"Prices per million tokens (updated {p.last_updated})", title_justify="left")
    for c in ("Model", "Input", "Output"):
        table.add_column(c)
    for name, price in sorted(p.table.items()):
        if model and model not in name:
            continue
        table.add_row(name, f"${price.input_per_mtok:.2f}", f"${price.output_per_mtok:.2f}")
    console.print(table)


from prune_cli import ladder  # noqa: E402,F401  (registers screen, promote and quick)


def main() -> None:
    """Entry point for the ``prune`` script."""
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if reconf is not None:
            try:
                reconf(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass
    try:
        app()
    except KeyboardInterrupt:
        err.print("interrupted; run again with --resume to continue")
        sys.exit(130)


if __name__ == "__main__":
    main()
