#!/usr/bin/env python3
"""Verify Omp evaluation PATH scoping and unchanged sync environment offline."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
MAKE = shutil.which("make")


def executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)



def main() -> None:
    with tempfile.TemporaryDirectory(prefix="make-omp-path-") as temporary:
        root = Path(temporary)
        home = root / "home"
        caller = root / "caller-bin"
        local = home / ".local" / "bin"
        bun = home / ".bun" / "bin"
        for directory in (caller, local, bun):
            directory.mkdir(parents=True)

        # Evaluation receives caller-first PATH and finds a fallback-only Omp.
        fallback_log = root / "fallback.json"
        executable(
            local / "omp",
            "#!/bin/sh\nprintf 'fallback\\n' > \"$OMP_SELECTED\"\n",
        )
        runner = root / "runner"
        executable(
            runner,
            "#!/usr/bin/python3\n"
            "import json, os, shutil\n"
            "with open(os.environ['OMP_LOG'], 'w', encoding='utf-8') as out:\n"
            "    json.dump({'path': os.environ['PATH'], 'omp': shutil.which('omp')}, out)\n",
        )
        env = {
            "HOME": str(home),
            "PATH": str(caller),
            "LC_ALL": "C",
            "OMP_LOG": str(fallback_log),
        }
        result = subprocess.run(
            [
                MAKE, "--no-print-directory", "-f", str(ROOT / "Makefile"),
                "--eval", "probe-omp-eval:\n\tcd evals && $(OMP_CODER_EVAL) run",
                "probe-omp-eval", f"CODER_EVAL={runner}",
            ], cwd=ROOT, env=env, text=True, capture_output=True,
        )
        if result.returncode:
            raise AssertionError(f"Omp evaluation probe failed ({result.returncode})\n{result.stdout}{result.stderr}")
        fallback = json.loads(fallback_log.read_text(encoding="utf-8"))
        expected_path = os.pathsep.join((str(caller), str(local), str(bun)))
        assert fallback == {"path": expected_path, "omp": str(local / "omp")}, fallback

        # A caller-provided Omp executable wins over both fallback directories.
        caller_omp = caller / "omp"
        executable(caller_omp, "#!/bin/sh\nexit 0\n")
        caller_log = root / "caller.json"
        env["OMP_LOG"] = str(caller_log)
        result = subprocess.run(
            [
                MAKE, "--no-print-directory", "-f", str(ROOT / "Makefile"),
                "--eval", "probe-omp-eval:\n\tcd evals && $(OMP_CODER_EVAL) run",
                "probe-omp-eval", f"CODER_EVAL={runner}",
            ], cwd=ROOT, env=env, text=True, capture_output=True,
        )
        if result.returncode:
            raise AssertionError(f"Caller Omp probe failed ({result.returncode})\n{result.stdout}{result.stderr}")
        caller_result = json.loads(caller_log.read_text(encoding="utf-8"))
        assert caller_result == {"path": expected_path, "omp": str(caller_omp)}, caller_result

        # Sync commands see exactly the caller's PATH, not the Omp fallbacks.
        sync_log = root / "sync-paths.json"
        for name in ("git", "python3"):
            executable(
                caller / name,
                "#!/usr/bin/python3\n"
                "import json, os\n"
                "p = os.environ['PATH']\n"
                "try: values = json.load(open(os.environ['SYNC_LOG']))\n"
                "except FileNotFoundError: values = []\n"
                "values.append(p)\n"
                "json.dump(values, open(os.environ['SYNC_LOG'], 'w'))\n",
            )
        env["SYNC_LOG"] = str(sync_log)
        result = subprocess.run(
            [MAKE, "--no-print-directory", "-f", str(ROOT / "Makefile"), "__git_sync_run"],
            cwd=ROOT, env=env, text=True, capture_output=True,
        )
        if result.returncode:
            raise AssertionError(f"sync PATH probe failed ({result.returncode})\n{result.stdout}{result.stderr}")
        sync_paths = json.loads(sync_log.read_text(encoding="utf-8"))
        assert sync_paths == [str(caller)] * 3, sync_paths

    print("Omp runner PATH scope and git sync PATH checks passed")


if __name__ == "__main__":
    main()
