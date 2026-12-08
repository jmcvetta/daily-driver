#!/usr/bin/env python3
"""Plan and dispatch one explicitly frozen v2 benchmark batch and route."""

from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import yaml

from evals_benchmark_v2_attempt import run_attempt, write_json

ROOT = Path(__file__).resolve().parent.parent
EVALS = ROOT / "evals"
V2 = EVALS / "benchmark-v2"
JUDGE = "omp-gpt-6.1-sol"
PLUGIN_REVISION = "417094eb4d49486410695ed5e8d7f0ac0fcf96f6"
ADAPTER_SHA256 = "e8594b69f1ec21999e9703b224677f4dfe2ada323bd79eef3eb005c680f25300"
LIMITS = {"max_turns": 100, "subject_seconds": 900, "task_seconds": 1200}
PILOT_ROUTES = {"gpt-6.1-sol", "k3.1-pro"}
PILOTS = {"core": "epic/02-too-big-for-one-pr", "pr-currency": "pr/08-omp-draft-currency",
          "issue-edge": "issue-deps/02-write-the-edge-without-asking",
          "readiness": "undertake/10-ready-is-marked-not-asked"}


def module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ValueError(f"cannot load {path}")
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[name] = loaded
    spec.loader.exec_module(loaded)
    return loaded


snapshot = module("benchmark_v2_snapshot", ROOT / "scripts/evals-benchmark-v2-snapshot.py")
legacy = module("benchmark_695_runner", ROOT / "scripts/evals-cohort-run.py")


def load_yaml(path: Path) -> dict:
    result = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(result, dict):
        raise ValueError(f"expected YAML mapping: {path}")
    return result


def selected_cases(batch: str, route: str, phase: str) -> tuple[list[str], list[str]]:
    if batch not in snapshot.BATCHES:
        raise ValueError("unknown batch")
    manifest = load_yaml(EVALS / "experiments/cohort-695.yaml")
    if route not in {item["id"] for item in manifest["routes"]}:
        raise ValueError("unknown route")
    if phase == "smoke":
        if batch != "core":
            raise ValueError("route smoke uses the independent core smoke inputs")
        return ["task-worktree/01-isolate-new-task-omp"], ["with-plugin"]
    if phase == "pilot":
        if route not in PILOT_ROUTES:
            raise ValueError("pilot route must be direct Sol or Kimi")
        return [PILOTS[batch]], ["bare", "with-plugin"]
    if phase == "cohort":
        return list(snapshot.BATCHES[batch]), ["bare", "with-plugin"]
    raise ValueError("unknown phase")


def run_path(value: str, resume: bool) -> Path:
    if not value:
        raise ValueError("an explicit run directory is required")
    path = (ROOT / value).resolve()
    if path == ROOT or "latest" in path.parts or "latest" in Path(value).parts:
        raise ValueError("run directory must be an explicit non-latest path")
    if path.exists() != resume:
        raise ValueError("resume requires an existing run root; a fresh run requires an unused root")
    return path


def verify_snapshot(batch: str, phase: str) -> dict:
    snapshot_phase = "smoke" if phase == "smoke" else "cohort"
    name = "smoke" if snapshot_phase == "smoke" else batch
    path = V2 / "frozen" / f"{name}.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    snapshot.verify(document, batch, snapshot_phase)
    relative = path.relative_to(ROOT).as_posix()
    committed = subprocess.run(["git", "show", f"HEAD:{relative}"], cwd=ROOT, capture_output=True, check=True).stdout
    if committed != path.read_bytes():
        raise ValueError("selected snapshot must be committed before dispatch")
    return document


def resolve_route(route: str) -> tuple[dict, dict]:
    protocol = load_yaml(EVALS / "experiments/cohort-695.yaml")
    (selected,) = [item for item in protocol["routes"] if item["id"] == route]
    experiment = load_yaml(ROOT / selected["experiment"])
    agent = experiment["defaults"]["agent"]
    requested = agent["model"].removesuffix(":high")
    if requested != selected["model"]:
        raise ValueError("route experiment model differs from frozen protocol")
    return selected, experiment


def check_toolchain() -> None:
    if subprocess.run(["omp", "--version"], capture_output=True, text=True, check=True).stdout.strip() != "omp/19.4.9":
        raise ValueError("benchmark-v2 requires Omp 19.4.9")
    from importlib.metadata import version
    if version("coder-eval") != "0.11.6":
        raise ValueError("benchmark-v2 requires coder-eval 0.11.6")
    import coder_eval_omp
    if not Path(coder_eval_omp.__file__).resolve().is_relative_to((EVALS / "coder-eval-omp/src").resolve()):
        raise ValueError("Omp adapter is not loaded from the pinned source tree")
    binary = shutil.which("coder-eval")
    if not binary or Path(binary).parent != Path(sys.executable).parent:
        raise ValueError("coder-eval does not belong to the pinned runner environment")
    tracked = subprocess.run(["git", "ls-files", "-z", "--", "evals/coder-eval-omp/src"],
                             cwd=ROOT, capture_output=True, check=True).stdout.decode().split("\0")
    paths = sorted(path for path in tracked if path)
    if not paths or snapshot.digest([(path, (ROOT / path).read_bytes()) for path in paths]) != ADAPTER_SHA256:
        raise ValueError("installed Omp adapter source differs from the benchmark toolchain pin")


def check_execution_prerequisites(route: dict) -> None:
    judge = module("benchmark_v2_preflight_judge", ROOT / "scripts/evals-judge.py")
    try:
        judge.check_available(judge.resolve_judge(JUDGE))
    except judge.JudgeError as error:
        raise ValueError(f"selected judge is unavailable: {error}") from error
    omp = judge.omp_binary()
    if not omp or not judge.omp_serves(omp, route["model"], dict(os.environ)):
        raise ValueError("selected subject route is unavailable")
    help_result = subprocess.run(["uv", "run", "--frozen", "python3", str(ROOT / "scripts/evals-record.py"), "--help"],
                                 cwd=ROOT, capture_output=True, text=True, check=True)
    if "--attempt-metadata" not in help_result.stdout or "--tasks-dir" not in help_result.stdout:
        raise ValueError("v2-aware recorder is not available")


def prepare_inputs(run: Path, cases: list[str], batch: str, phase: str) -> tuple[Path, Path]:
    original = run / "tasks"
    fixture_source = V2 / ("smoke/fixtures" if phase == "smoke" else f"fixtures/{batch}")
    fixture_target = run / ("fixtures" if phase == "smoke" else f"fixtures/{batch}")
    shutil.copytree(fixture_source, fixture_target)
    source_root = V2 / ("smoke/tasks" if phase == "smoke" else "tasks")
    for case in cases:
        source = source_root / f"{case}.yaml"
        target = original / f"{case}.yaml"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        assert_safe_task(load_yaml(target), materialized=False)
    judge = module("benchmark_v2_judge", ROOT / "scripts/evals-judge.py")
    judge.materialize(original, run / "tasks-judged")
    for case in cases:
        assert_safe_task(load_yaml(run / "tasks-judged" / f"{case}.yaml"), materialized=True)
    return original, run / "tasks-judged"


def treatment(run: Path) -> Path:
    archive = subprocess.run(["git", "archive", PLUGIN_REVISION], cwd=ROOT, capture_output=True, check=True).stdout
    import io
    directory = run / "treatment"
    directory.mkdir()
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as source:
        source.extractall(directory, filter="data")
    return directory


def tree_digest(directory: Path) -> str:
    entries = []
    for path in sorted(directory.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"symlink is not allowed in preserved inputs: {path}")
        if path.is_file():
            entries.append((path.relative_to(directory).as_posix(), path.read_bytes()))
    return snapshot.digest(sorted(entries))


def pinned_treatment_digest() -> str:
    import io
    archive = subprocess.run(["git", "archive", PLUGIN_REVISION], cwd=ROOT, capture_output=True, check=True).stdout
    entries = []
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as source:
        for member in source:
            if member.isdir():
                continue
            if not member.isfile():
                raise ValueError("pinned treatment archive contains a non-regular entry")
            stream = source.extractfile(member)
            if stream is None:
                raise ValueError("pinned treatment archive contains an unreadable entry")
            entries.append((member.name, stream.read()))
    return snapshot.digest(sorted(entries))


def verify_resume_inputs(run: Path, cases: list[str], batch: str, phase: str, campaign: dict) -> tuple[Path, Path, Path]:
    original, judged, plugin = run / "tasks", run / "tasks-judged", run / "treatment"
    source_root = V2 / ("smoke/tasks" if phase == "smoke" else "tasks")
    fixture_source = V2 / ("smoke/fixtures" if phase == "smoke" else f"fixtures/{batch}")
    fixture_copy = run / ("fixtures" if phase == "smoke" else f"fixtures/{batch}")
    if (tree_digest(fixture_source) != tree_digest(fixture_copy) or
            tree_digest(plugin) != campaign["treatment_sha256"] or
            campaign["treatment_sha256"] != pinned_treatment_digest()):
        raise ValueError("preserved fixture or treatment differs from its run identity")
    expected = {f"{case}.yaml" for case in cases}
    if {p.relative_to(original).as_posix() for p in original.rglob("*.yaml")} != expected:
        raise ValueError("preserved original task tree differs from the selected cases")
    judge = module("benchmark_v2_resume_judge", ROOT / "scripts/evals-judge.py")
    for case in cases:
        relative = Path(f"{case}.yaml")
        if (original / relative).read_bytes() != (source_root / relative).read_bytes():
            raise ValueError("preserved original task differs from the frozen input")
        expected_task = load_yaml(original / relative)
        for _, criterion, _ in judge.task_criteria(expected_task):
            criterion["enabled"] = False
        if load_yaml(judged / relative) != expected_task:
            raise ValueError("preserved executable task differs from the judge materialization")
    return original, judged, plugin


def preserved_attempt(attempt: Path, raw_run: Path, identity: dict) -> bool:
    try:
        if json.loads((attempt / "dispatch.json").read_text()) != identity:
            return False
        receipt = json.loads((attempt / "record-receipt.json").read_text())
        record_path = Path(receipt["path"]).resolve()
        if not record_path.is_relative_to((EVALS / "provenance").resolve()):
            return False
        content = record_path.read_bytes()
        if hashlib.sha256(content).hexdigest() != receipt["sha256"]:
            return False
        record = json.loads(content)
        raw = json.loads((raw_run / "run.json").read_text())
        (result,) = raw["task_results"]
        (case,) = record["cases"]
        return (record["experiment_id"] == identity["campaign"] and record["run_id"] == raw["run_id"] and
                (result["variant_id"], result["task_id"], result.get("replicate_index", 0)) ==
                (identity["variant_id"], identity["task_id"], 0) and
                (case["variant_id"], case["task_id"], case.get("replicate_index", 0)) ==
                (identity["variant_id"], identity["task_id"], 0) and
                case.get("outcome") in {"succeeded", "failed", "error", "incomplete"} and
                all(case.get("metadata", {}).get(key) == value for key, value in identity.items()))
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return False


def limit_cause(run: Path, result: dict, watchdog: bool) -> str | None:
    if watchdog:
        return "whole_task_watchdog"
    artifact = run / result["variant_id"] / result["task_id"] / f"{result.get('replicate_index', 0):02d}" / "task.json"
    if artifact.is_file() and json.loads(artifact.read_text()).get("max_turns_exhausted"):
        return "turn_limit"
    evidence = list(run.rglob("omp-protocol-observations.json"))
    if len(evidence) > 1:
        raise ValueError("ambiguous Omp limit evidence")
    if evidence:
        observations = json.loads(evidence[0].read_text())["omp_settlement_evidence"]["attempts"]
        reasons = {item.get("exit_reason") for item in observations}
        if "max_turns" in reasons:
            return "turn_limit"
        if "timeout" in reasons:
            return "subject_elapsed_limit"
    return None


def command_overrides(model: str, plugins: list[dict], upstream: list[str] | None) -> list[str]:
    values = {"run_limits.max_turns": 100, "run_limits.turn_timeout": 900,
              "run_limits.task_timeout": 1200, "run_limits.stop_early": None, "agent.model": model + ":high",
              "agent.extra_args": [], "agent.plugins": plugins,
              "agent.vercel_gateway_only": upstream}
    return [part for key, value in values.items() for part in ("-D", f"{key}={json.dumps(value, separators=(',', ':'))}")]

def assert_safe_task(task: dict, *, materialized: bool) -> None:
    for section in ("success_criteria", "post_failure_criteria"):
        for criterion in task.get(section, []):
            if criterion.get("enabled", True) is False:
                continue
            if criterion.get("type") == "llm_judge" or (materialized and criterion.get("type") == "agent_judge"):
                raise ValueError("selected task contains an enabled unsupported judge")


def validate_resolved(task_file: Path, experiment_file: Path, variant_id: str, overrides: list[str]) -> None:
    from coder_eval.cli.run_command import _build_overrides
    from coder_eval.orchestration.experiment import DEFAULT_EXPERIMENT_PATH, load_experiment, resolve_task_for_variant
    from coder_eval.orchestration.overrides import apply_overrides
    from coder_eval.orchestration.task_loader import load_task
    from coder_eval.plugins import load_plugins

    load_plugins()
    default = load_experiment(DEFAULT_EXPERIMENT_PATH)
    experiment = load_experiment(experiment_file)
    assert_safe_task(load_yaml(task_file), materialized=False)
    task, _ = load_task(task_file)
    (variant,) = [item for item in experiment.variants if item.variant_id == variant_id]
    resolved, lineage, _ = resolve_task_for_variant(default, task, experiment, variant)
    parsed = _build_overrides(model=None, driver=None, set_overrides=overrides[1::2])
    apply_overrides(resolved, parsed, lineage=lineage)
    limits = resolved.run_limits
    if (limits.max_turns, limits.turn_timeout, limits.task_timeout, limits.stop_early) != (100, 900, 1200, None):
        raise ValueError(f"resolved limits differ from v2 protocol: {task_file}")
    if resolved.simulation and resolved.simulation.enabled:
        raise ValueError("simulation is not a v2 benchmark subject")
    if resolved.agent.type != "omp" or resolved.agent.model != parsed["agent.model"]:
        raise ValueError(f"resolved subject route differs from v2 protocol: {task_file}")
    if (resolved.agent.plugins != parsed["agent.plugins"] or
            resolved.agent.vercel_gateway_only != parsed["agent.vercel_gateway_only"] or
            resolved.agent.extra_args != parsed["agent.extra_args"]):
        raise ValueError(f"resolved treatment, effort, or upstream differs from v2 protocol: {task_file}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", required=True, choices=tuple(snapshot.BATCHES))
    parser.add_argument("--route", required=True)
    parser.add_argument("--phase", required=True, choices=("smoke", "pilot", "cohort"))
    parser.add_argument("--run", required=True)
    parser.add_argument("--judge", required=True)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="plan without requiring a committed batch freeze")
    args = parser.parse_args()
    try:
        if args.judge != JUDGE:
            raise ValueError("judge differs from the frozen protocol")
        cases, variants = selected_cases(args.batch, args.route, args.phase)
        run = run_path(args.run, args.resume)
        frozen = {} if args.dry_run else verify_snapshot(args.batch, args.phase)
        route, experiment = resolve_route(args.route)
        source_root = V2 / ("smoke/tasks" if args.phase == "smoke" else "tasks")
        upstream = experiment["defaults"]["agent"].get("vercel_gateway_only")
        for variant in variants:
            plugins = [] if variant == "bare" else [{"type": "local", "path": str(run / "treatment")}]
            flags = command_overrides(route["model"], plugins, upstream)
            for case in cases:
                validate_resolved(source_root / f"{case}.yaml", ROOT / route["experiment"], variant, flags)
        if args.dry_run:
            for variant in variants:
                for case in cases:
                    print(f"{variant} {case} max_turns=100 subject_seconds=900 task_seconds=1200")
            return 0
        return dispatch(args, run, frozen, route, experiment, cases, variants)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, yaml.YAMLError) as error:
        print(f"benchmark-v2: {error}", file=sys.stderr)
        return 1


def dispatch(args, run: Path, frozen: dict, route: dict, experiment: dict, cases: list[str], variants: list[str]) -> int:
    if args.resume and (run / "provider-pushback.json").exists():
        raise ValueError("provider pushback was recorded; do not resume dispatch")
    check_toolchain()
    check_execution_prerequisites(route)
    experiment_id = f"benchmark-v2-{args.batch}-{args.route}-{args.phase}"
    expected_manifest = {"experiment_id": experiment_id, "batch": args.batch, "route": args.route,
                         "phase": args.phase, "judge": args.judge, "plugin_revision": PLUGIN_REVISION,
                         "limits": LIMITS, "snapshot": frozen, "omp_version": "19.4.9",
                         "coder_eval_version": "0.11.6", "adapter_sha256": ADAPTER_SHA256}
    if args.resume:
        campaign = json.loads((run / "campaign.json").read_text())
        if {key: value for key, value in campaign.items() if key != "treatment_sha256"} != expected_manifest:
            raise ValueError("preserved campaign differs from the requested run")
        original, judged, plugin = verify_resume_inputs(run, cases, args.batch, args.phase, campaign)
    else:
        run.mkdir(parents=True, exist_ok=False)
        original, judged = prepare_inputs(run, cases, args.batch, args.phase)
        plugin = treatment(run)
        campaign = {**expected_manifest, "treatment_sha256": tree_digest(plugin)}
        write_json(run / "campaign.json", campaign)
    env = os.environ.copy()
    env.pop("CODER_EVAL_OMP_OFFLINE_ISSUE_EDGE_SHA256", None)
    env.update({"CODER_EVAL_STOP_ON_PROVIDER_PUSHBACK": "1", "CODER_EVAL_BENCHMARK_V2": "1", "TELEMETRY_ENABLED": "false"})
    env["CODER_EVAL_BENCHMARK_V2_OMP_PRICES"] = str(V2 / "pricing/omp.json")
    if args.batch == "issue-edge":
        stub = V2 / "fixtures/issue-edge/bin/gh"
        env["CODER_EVAL_OMP_OFFLINE_ISSUE_EDGE_SHA256"] = hashlib.sha256(stub.read_bytes()).hexdigest()
    if not shutil.which("coder-eval"):
        raise ValueError("coder-eval is unavailable in the pinned runner environment")
    for variant in variants:
        variant_config = next(v for v in experiment["variants"] if v["variant_id"] == variant)
        arm = copy.deepcopy(experiment)
        arm["experiment_id"] = experiment_id
        arm["variants"] = [variant_config]
        experiment_file = run / f"{variant}.yaml"
        experiment_text = yaml.safe_dump(arm, sort_keys=False)
        if experiment_file.exists():
            if not args.resume or experiment_file.read_text() != experiment_text:
                raise ValueError("preserved variant experiment differs from the selected route")
        else:
            experiment_file.write_text(experiment_text, encoding="utf-8")
        for case in cases:
            task_file = judged / f"{case}.yaml"
            task = load_yaml(task_file)
            task_id = task["task_id"]
            attempt = run / "attempts" / f"{variant}__{case.replace('/', '__')}"
            raw_run = attempt / attempt.name
            identity = {"variant_id": variant, "task_id": task_id, "replicate_index": 0,
                        "campaign": experiment_id, "batch": args.batch, "route": args.route,
                        "phase": args.phase, "limits": LIMITS, "plugin_revision": PLUGIN_REVISION}
            if attempt.exists():
                if not args.resume or not preserved_attempt(attempt, raw_run, identity):
                    raise ValueError(f"cannot resume ambiguous or unrecorded attempt: {attempt.name}")
                print(f"benchmark-v2: preserving recorded {attempt.name}", flush=True)
                continue
            plugins = [] if variant == "bare" else [{"type": "local", "path": str(plugin)}]
            upstream = experiment["defaults"]["agent"].get("vercel_gateway_only")
            command = ["coder-eval", "run", "--run-dir", str(raw_run), "--max-parallel", "1", "--repeats", "1",
                       "-e", str(experiment_file), *command_overrides(route["model"], plugins, upstream), str(task_file)]
            code, expired = run_attempt(command, attempt_dir=attempt, run_dir=raw_run, cwd=EVALS,
                                        env=env, identity=identity)
            raw = raw_run / "run.json"
            if not raw.is_file():
                print(f"benchmark-v2: no terminal run for {task_id}; dispatch stopped", file=sys.stderr)
                return max(code, 1)
            document = json.loads(raw.read_text())
            (result,) = document["task_results"]
            if (result.get("task_id"), result.get("variant_id"), result.get("replicate_index", 0)) != (task_id, variant, 0):
                raise ValueError("terminal run identity does not match dispatched attempt")
            cause = limit_cause(raw_run, result, expired)
            metadata = attempt / "attempt-metadata.json"
            write_json(metadata, {"attempts": [{**identity, "limit_cause": cause}]})
            reason = legacy.pushback_reason(result)
            if reason:
                write_json(run / "provider-pushback.json", {**identity, "reason": reason, "next_dispatch": "stopped"})
            if cause is None and reason is None and result.get("status") in {"SUCCESS", "FAILURE"}:
                judge = subprocess.run(["uv", "run", "--frozen", "python3", str(ROOT / "scripts/evals-judge.py"), "judge-run", str(raw_run),
                                        "--judge", args.judge, "--tasks-dir", str(original), "--max-parallel", "1"],
                                       cwd=ROOT, env=env, check=False)
                if judge.returncode:
                    return judge.returncode
            record = subprocess.run(["uv", "run", "--frozen", "python3", str(ROOT / "scripts/evals-record.py"), str(raw_run),
                                     "--experiment", str(experiment_file), "--output", str(EVALS / "provenance"),
                                     "--prices", str(V2 / "pricing/recorder.yaml"),
                                     "--attempt-metadata", str(metadata), "--tasks-dir", str(original)],
                                    cwd=ROOT, env=env, capture_output=True, text=True, check=False)
            if record.stdout:
                print(record.stdout, end="")
            if record.stderr:
                print(record.stderr, end="", file=sys.stderr)
            if reason:
                return 2
            if record.returncode or not legacy._has_record_artifact(record.stdout):
                raise ValueError("recording did not produce a verifiable artifact")
            candidates = []
            for line in record.stdout.splitlines():
                candidate = Path(line.strip())
                if line.strip() and candidate.suffix == ".json":
                    candidate = candidate if candidate.is_absolute() else ROOT / candidate
                    if candidate.is_file():
                        candidates.append(candidate.resolve())
            if len(candidates) != 1:
                raise ValueError("recording output did not identify exactly one artifact")
            record_path = candidates[0]
            write_json(attempt / "record-receipt.json", {
                "path": str(record_path), "sha256": hashlib.sha256(record_path.read_bytes()).hexdigest(),
            })
            if not preserved_attempt(attempt, raw_run, identity):
                raise ValueError("recorded attempt does not reconcile with its dispatch identity")
            if expired or (code and cause is None and not (code == 1 and result.get("status") == "FAILURE")):
                return max(code, 1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
