"""Generates the RepoNecromancer samples. Deterministic: same output every run.
Each sample is three files in this folder:
  <name>.py    the function with a planted bug (the only code that runs in the sandbox)
  <name>.txt   what a user pastes: the description, then the code
  <name>.json  the expected extraction (CodeClaims), replayed by the web sample route
  python -m apps.repo_necromancer.samples.generate           write the files
  python -m apps.repo_necromancer.samples.generate --check   exit 1 if the files differ
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent

# name: (description, claims). Each claim: (id, statement, kind, params)
SAMPLES = {
    "planted_rounding": (
        "round_money rounds a money amount down to whole cents. An amount below zero counts as 0, so the result is never negative.",
        [("c1", "The result is never negative.", "non_negative",
          {"function": "round_money", "arg_type": "float"})],
    ),
    "planted_timezone": (
        "wib_to_utc_hour converts an hour in Jakarta time (UTC+7) to the UTC hour. It always returns 0 to 23.",
        [("c1", "The result is always an hour from 0 to 23.", "bounded",
          {"function": "wib_to_utc_hour", "arg_type": "int", "min": "0", "max": "23"})],
    ),
    "planted_empty_input": (
        "average_word_length returns the average number of letters per word. It never returns a negative number.",
        [("c1", "The result is never negative.", "non_negative",
          {"function": "average_word_length", "arg_type": "str"})],
    ),
}


def render(name: str) -> dict[str, str]:
    description, claims = SAMPLES[name]
    source = (HERE / f"{name}.py").read_text(encoding="utf-8")
    data = {
        "source": source,
        "description": description,
        "claims": [{"id": i, "statement": s, "kind": k, "params": p} for i, s, k, p in claims],
    }
    return {
        f"{name}.txt": f"{description}\n\n{source}",
        f"{name}.json": json.dumps(data, indent=2) + "\n",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    check = parser.parse_args(argv).check
    stale = []
    for name in SAMPLES:
        for filename, text in render(name).items():
            path = HERE / filename
            if check:
                if not path.is_file() or path.read_text(encoding="utf-8") != text:
                    stale.append(filename)
            else:
                path.write_text(text, encoding="utf-8")
    if stale:
        print("Out of date:", ", ".join(stale))
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
