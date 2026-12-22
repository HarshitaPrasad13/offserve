"""Write a fake engine file (`*.fake.json`) from a golden dataset (Phase 4 step 5, rule 27).

The fake engine answers each golden question with the dataset's own expected answer, so it
passes the eval gate, and fails a share of all chats with a 500, so the canary's error check
rolls it back. It is a test double for rollouts, never a model. The dataset is only read.

    python evals/make_fake_model.py evals/general/v1.jsonl ~/models/faulty.fake.json \\
        --error-percent 20

Answers: `exact` and `contains` cases get the expected text, `json` cases the expected object
as JSON. `regex` cases get no answer (a pattern is not an answer), so the fake says
"I don't know" to them.
"""

import argparse
import json
import sys
from pathlib import Path


def answers_from(dataset: Path) -> dict[str, str]:
    answers = {}
    for line in dataset.read_text().splitlines():
        if not line.strip():
            continue
        case = json.loads(line)
        users = [m for m in case["messages"] if m.get("role") == "user"]
        if not users:
            continue
        question = users[-1]["content"]
        if case["check"] in ("exact", "contains"):
            answers[question] = str(case["expected"])
        elif case["check"] == "json":
            answers[question] = json.dumps(case["expected"])
    return answers


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dataset", type=Path, help="a golden dataset, like evals/general/v1.jsonl")
    parser.add_argument("out", type=Path, help="the file to write; its name must end .fake.json")
    parser.add_argument("--error-percent", type=int, default=20, help="0 to 100 (default 20)")
    args = parser.parse_args(argv)
    if not 0 <= args.error_percent <= 100:
        parser.error("--error-percent must be from 0 to 100")
    if not args.out.name.endswith(".fake.json"):
        parser.error("the output file name must end with .fake.json")
    content = {
        "engine": "fake",
        "error_percent": args.error_percent,
        "answers": answers_from(args.dataset),
    }
    args.out.write_text(json.dumps(content, indent=2) + "\n")
    print(f"wrote {args.out} with {len(content['answers'])} answers", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
