"""Record the Docker sandbox results of the bundled samples: python -m apps.repo_necromancer.samples.record_runs

A host without Docker shows these recorded results for the unedited samples, marked as
recorded. Run this again after changing a sample, the test generator or the runner.
Needs Docker and the sandbox image.
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from pathlib import Path

from apps.repo_necromancer import sandbox
from apps.repo_necromancer.postverify import testable_claims
from apps.repo_necromancer.schema import CodeClaims
from apps.repo_necromancer.testgen import generate_module

HERE = Path(__file__).parent


def sample_modules() -> list[tuple[str, str, str]]:
    """(name, source, test module) for every bundled sample, as post_verify builds them."""
    found = []
    for path in sorted(HERE.glob("*.json")):
        if path.name == sandbox.RECORDED_RUNS.name:
            continue
        claims = CodeClaims.model_validate_json(path.read_text(encoding="utf-8"))
        testable = testable_claims(claims)
        if testable:
            found.append((path.stem, claims.source, generate_module(claims.model_copy(update={"claims": testable}))))
    return found


def main() -> int:
    if not sandbox.docker_available():
        print("Docker or the sandbox image is not available.", file=sys.stderr)
        return 1
    runs = {}
    for name, source, module in sample_modules():
        results = sandbox.run_tests(source, module, {})
        runs[sandbox.recording_key(source, module)] = [
            {key: value for key, value in asdict(result).items() if key != "recorded"} for result in results
        ]
        print(name, [result.status for result in results])
    sandbox.RECORDED_RUNS.write_text(json.dumps(runs, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
