"""Run generated tests in a Docker container with no network access.

There is no subprocess fallback: without Docker no code runs. Unless
ALLOW_FREEFORM_CODE is true, only the bundled sample functions (samples/*.py) run.
A host without Docker (a serverless demo) can still show the bundled samples: their
results were recorded with Docker (samples/recorded_runs.json, made by
samples/record_runs.py) and are returned only for the exact same source and tests,
marked as recorded. An edited claim or source has no recording and is refused.
The runner prints its result on stdout, so code that runs in the sandbox could
forge that line. That only changes the report for its own run.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from apps.repo_necromancer.sandbox_runner import MARK
from core.errors import StageError

HERE = Path(__file__).parent
BUNDLED_DIR = HERE / "samples"
RECORDED_RUNS = BUNDLED_DIR / "recorded_runs.json"
IMAGE = "repo-necromancer-sandbox:1"
TIMEOUT_SECONDS = 20
MEMORY = "256m"
CPUS = "1"
MAX_OUTPUT_BYTES = 64_000
MAX_SOURCE_BYTES = 100_000
_TRUE = {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class TestResult:
    __test__ = False  # not a pytest class
    test: str
    status: str  # "passed", "failed" or "error"
    examples: int | None
    counterexample: str | None
    error: str | None
    recorded: bool = False  # True: replayed from a Docker run recorded earlier, not run now


def _fail(message: str) -> StageError:
    return StageError("verify", message)


def freeform_allowed(environ: Mapping[str, str]) -> bool:
    return environ.get("ALLOW_FREEFORM_CODE", "").strip().lower() in _TRUE


def docker_available() -> bool:
    """True if the Docker daemon answers and the sandbox image exists."""
    if shutil.which("docker") is None:
        return False
    try:
        done = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def is_bundled(source: str, directory: Path = BUNDLED_DIR) -> bool:
    if not directory.is_dir():
        return False
    return any(p.read_text(encoding="utf-8").strip() == source.strip() for p in directory.glob("*.py"))


def docker_command(workdir: Path, name: str) -> list[str]:
    """The docker run command. No network, limited memory, CPU, processes and time."""
    return [
        "docker", "run", "--rm", "--name", name,
        "--network", "none",
        "--memory", MEMORY, "--memory-swap", MEMORY, "--cpus", CPUS, "--pids-limit", "64",
        "--read-only", "--tmpfs", "/tmp:rw,noexec,size=64m",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--user", "65534:65534",
        "-v", f"{workdir}:/work:ro",
        "-e", "HYPOTHESIS_STORAGE_DIRECTORY=/tmp/hypothesis", "-e", "PYTHONDONTWRITEBYTECODE=1",
        IMAGE, "timeout", "-s", "KILL", str(TIMEOUT_SECONDS), "python", "sandbox_runner.py",
    ]


def check_allowed(source: str, environ: Mapping[str, str]) -> None:
    """Raise StageError unless this source may run."""
    if len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise _fail("The source is too large to run.")
    if not freeform_allowed(environ) and not is_bundled(source):
        raise _fail("Only the bundled sample functions can run. Free-form code is switched off.")


def recording_key(source: str, test_module: str) -> str:
    return hashlib.sha256((source.strip() + "\0" + test_module).encode("utf-8")).hexdigest()


def recorded_results(source: str, test_module: str, path: Path = RECORDED_RUNS) -> list[TestResult] | None:
    """The recorded results for exactly this bundled source and test module, or None."""
    if not path.is_file() or not is_bundled(source):
        return None
    entries = json.loads(path.read_text(encoding="utf-8")).get(recording_key(source, test_module))
    if entries is None:
        return None
    return [TestResult(**{**entry, "recorded": True}) for entry in entries]


def parse_output(output: str) -> list[TestResult]:
    lines = [line for line in output.splitlines() if line.startswith(MARK)]
    if not lines:
        raise _fail("The sandbox returned no result.")
    try:
        return [TestResult(**entry) for entry in json.loads(lines[-1][len(MARK):])]
    except (ValueError, TypeError) as exc:
        raise _fail("The sandbox result could not be read.") from exc


def _write_files(workdir: Path, source: str, test_module: str) -> None:
    workdir.chmod(0o755)
    (workdir / "target.py").write_text(source, encoding="utf-8")
    (workdir / "test_generated.py").write_text(test_module, encoding="utf-8")
    shutil.copy(HERE / "sandbox_runner.py", workdir / "sandbox_runner.py")
    for path in workdir.iterdir():
        path.chmod(0o644)


def _execute(command: list[str], name: str) -> tuple[str, int]:
    """Run with a wall-time limit and an output cap. Returns (stdout, exit code)."""
    proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    timer = threading.Timer(TIMEOUT_SECONDS + 10, lambda: subprocess.run(["docker", "rm", "-f", name], capture_output=True))
    timer.start()
    try:
        data = proc.stdout.read(MAX_OUTPUT_BYTES + 1)
        if len(data) > MAX_OUTPUT_BYTES:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)
            raise _fail("The code printed too much output.")
        proc.wait()
    finally:
        timer.cancel()
        proc.stdout.close()
    return data.decode("utf-8", "replace"), proc.returncode


def run_tests(source: str, test_module: str, environ: Mapping[str, str]) -> list[TestResult]:
    """Run test_module against source in the sandbox. Raises StageError("verify") on any failure to run."""
    check_allowed(source, environ)
    if not docker_available():
        recorded = recorded_results(source, test_module)
        if recorded is not None:
            return recorded
        raise _fail("Docker is not available, so no code was run. There is no fallback.")
    with tempfile.TemporaryDirectory(prefix="necro_") as tmp:
        workdir = Path(tmp)
        _write_files(workdir, source, test_module)
        name = f"necro-{workdir.name}"
        output, code = _execute(docker_command(workdir, name), name)
    if code == 137:
        raise _fail(f"The code ran longer than {TIMEOUT_SECONDS} seconds or used too much memory.")
    return parse_output(output)
