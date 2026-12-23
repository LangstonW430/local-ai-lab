"""`lab run` and `lab preflight`."""

from __future__ import annotations

import argparse
import tomllib

from lab.clients import CLIENTS, make_client
from lab.core.access import require_access
from lab.core.config import data_dir, load_settings, repo_root
from lab.core.harness import load_config
from lab.core.types import SPLITS
from lab.runner.batch import BatchSpec, load_configs, plan_runs, run_batch, select_tasks
from lab.runner.preflight import check_fit, check_server, describe
from lab.storage import Store
from lab.tasks.registry import BENCHES, get_bench


def _common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--client", choices=CLIENTS, default="lmstudio")
    parser.add_argument("--task", nargs="+", action="extend", metavar="ID", help="only these tasks")
    parser.add_argument("--allow-locked", action="store_true", help="use the locked split (logged)")
    parser.add_argument("--model", help="LM Studio: which loaded model. Anthropic: model id")
    parser.add_argument("--use-anthropic", action="store_true", help="allow the paid Anthropic API")
    parser.add_argument("--max-cost-usd", type=float, help="hard spending cap for the Anthropic API, per batch")


def _client(args: argparse.Namespace):
    return make_client(
        args.client, load_settings(), use_anthropic=args.use_anthropic,
        max_cost_usd=args.max_cost_usd, model=args.model,
    )


def _run(args: argparse.Namespace) -> int:
    require_access(args.split, allow_locked=args.allow_locked, action="load tasks", note=f"batch {args.batch}")
    client = _client(args)
    bench = get_bench(args.bench)
    spec = BatchSpec(
        batch=args.batch, bench=args.bench, split=args.split, harnesses=args.harness,
        repeats=args.repeats, seed=args.seed, task_ids=args.task, max_hours=args.max_hours,
        allow_locked=args.allow_locked, skip_preflight=args.skip_preflight,
    )
    with Store() as store:
        if args.client == "anthropic":
            from lab.clients.anthropic import confirm_cost

            # The cap covers the whole batch, including what earlier sessions spent.
            client.resume_spend(data_dir() / "anthropic_spend.json", spec.batch, store.batch_cost(spec.batch))
            configs = load_configs(spec.harnesses, spec.bench)
            tasks = select_tasks(bench, spec.split, spec.task_ids)
            done = store.done_keys(spec.batch)
            calls = [
                (bench.estimate_prompt_tokens(p.task), p.config.max_tokens, p.config.max_steps)
                for p in plan_runs(tasks, configs, spec.repeats)
                if p.key not in done
            ]
            confirm_cost(client, calls, yes=args.yes)
        summary = run_batch(spec, bench, client, store)
        if args.client == "anthropic":
            print(f"spent on this batch so far: ${client.spent_usd:.4f}")
    return summary.exit_code


def _all_harnesses(bench: str) -> list:
    configs = []
    for path in sorted((repo_root() / "harnesses").glob("*/harness.toml")):
        try:
            config = load_config(path.parent)
        except (OSError, KeyError, ValueError, ImportError, AttributeError, tomllib.TOMLDecodeError) as exc:
            print(f"warning: harness {path.parent.name} does not load: {exc!r}")
            continue
        if bench in config.benches:
            configs.append(config)
    return configs


def _preflight(args: argparse.Namespace) -> int:
    require_access(args.split, allow_locked=args.allow_locked, action="preflight")
    client = _client(args)
    report = check_server(client)
    for bench_id in [args.bench] if args.bench else BENCHES:
        try:
            bench = get_bench(bench_id)
            configs = load_configs(args.harness, bench_id) if args.harness else _all_harnesses(bench_id)
            tasks = select_tasks(bench, args.split, args.task)
        except (ModuleNotFoundError, FileNotFoundError, ValueError) as exc:
            if args.bench:
                raise
            print(f"{bench_id}: skipped ({exc})")
            continue
        if not configs:
            print(f"{bench_id}: skipped (no harness supports it)")
            continue
        before = len(report.misfits)
        check_fit(report, bench, tasks, configs)
        print(f"{bench_id}/{args.split}: {len(tasks)} tasks, {len(configs)} harnesses, "
              f"{len(report.misfits) - before} do not fit")
    print(describe(report, args.split))
    return 0 if report.ok else 1


def register_cli(subparsers) -> None:
    run = subparsers.add_parser("run", help="run a batch of benchmark attempts (resumable)")
    run.add_argument("--bench", choices=BENCHES, required=True)
    run.add_argument("--split", choices=SPLITS, default="tune")
    run.add_argument("--harness", action="append", required=True, help="repeat to compare harnesses")
    run.add_argument("--batch", required=True, help="name; use the same name again to resume")
    run.add_argument("--repeats", type=int, default=1)
    run.add_argument("--seed", type=int, default=0)
    run.add_argument("--max-hours", type=float, help="start no new run after this long")
    run.add_argument("--skip-preflight", action="store_true", help="run tasks that may not fit the context")
    run.add_argument("--yes", action="store_true", help="accept the Anthropic cost estimate")
    _common(run)
    run.set_defaults(func=_run)

    preflight = subparsers.add_parser("preflight", help="check the server, model and context size")
    preflight.add_argument("--bench", choices=BENCHES)
    preflight.add_argument("--split", choices=SPLITS, default="tune")
    preflight.add_argument("--harness", action="append")
    _common(preflight)
    preflight.set_defaults(func=_preflight)
