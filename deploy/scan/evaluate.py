#!/usr/bin/env python3
"""Decides what the image and secret scan blocks (Phase 5 step 6, rules 31 to 33).

`./dev.sh scan` runs Trivy on each image and on the git-tracked files, then this script:

    evaluate.py check-ignore FILE [--today YYYY-MM-DD]
        Checks the exceptions file (.trivyignore.yaml): every entry needs a reason
        (`statement`) and an end date (`expired_at`) at most 90 days ahead. Exit 1 if not.

    evaluate.py report --out FILE [--database-date DATE]
                       --target KIND NAME TRIVY_JSON ... [--skipped NAME ...]
        Prints one line per target and the findings that block, writes one JSON report, and
        exits 1 if anything blocks. KIND is `ours` (our images), `third-party` (images we run
        but do not build) or `git` (the git-tracked files).

What blocks: in our images, a CRITICAL or HIGH vulnerability that has a fixed version; a
secret in our images or in the git files. Everything else is only reported. A secret's value
is never printed, and is left out of the JSON report.

Only the standard library, plus PyYAML for the exceptions file.
"""

import argparse
import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

MAX_EXCEPTION_DAYS = 90
BLOCKING_SEVERITIES = ("CRITICAL", "HIGH")
SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN")
# Kinds of target in which a secret blocks.
NO_SECRETS = ("ours", "git")
SKIPPED_NOTE = "skipped (not on this machine)"


def check_ignore(path: Path, today: date) -> list[str]:
    """The problems in the exceptions file, as messages (none: it is fine)."""
    try:
        import yaml
    except ImportError:
        return ["PyYAML is needed to read it (Ubuntu: sudo apt install python3-yaml)"]
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ["it is missing; restore it from git"]
    except (OSError, UnicodeDecodeError) as exc:
        return [f"cannot read it: {exc}"]
    except yaml.YAMLError as exc:
        return [f"it is not valid YAML: {exc}"]
    if data is None:
        return []
    if not isinstance(data, dict):
        return ["it must be a mapping of lists (vulnerabilities:, secrets:, ...)"]
    latest = today + timedelta(days=MAX_EXCEPTION_DAYS)
    problems = []
    for section, entries in data.items():
        if entries is None:
            continue
        if not isinstance(entries, list):
            problems.append(f"{section} must be a list")
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                problems.append(
                    f"each entry under {section} must have id, statement and expired_at"
                )
                continue
            ident = str(entry.get("id") or f"an entry under {section} with no id")
            statement = entry.get("statement")
            if not isinstance(statement, str) or not statement.strip():
                problems.append(f"{ident} has no statement (say why it is safe to ignore)")
            if entry.get("expired_at") is None:
                problems.append(
                    f"{ident} has no expired_at (a date at most {MAX_EXCEPTION_DAYS} days ahead)"
                )
                continue
            ends = _as_date(entry["expired_at"])
            if ends is None:
                problems.append(f"{ident} has an expired_at that is not a date (YYYY-MM-DD)")
            elif ends > latest:
                problems.append(
                    f"{ident} ends on {ends}, more than {MAX_EXCEPTION_DAYS} days ahead "
                    f"(at most {latest})"
                )
    return problems


def _as_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()
    except ValueError:
        return None


def summarize(kind: str, name: str, report: dict) -> dict:
    """One target: counts by severity, secrets, what blocks, and the report without any
    secret's surrounding code."""
    counts = dict.fromkeys(SEVERITIES, 0)
    secrets = 0
    blocking = []
    for result in report.get("Results") or []:
        where = result.get("Target", "")
        for vuln in result.get("Vulnerabilities") or []:
            severity = vuln.get("Severity", "UNKNOWN")
            counts[severity if severity in counts else "UNKNOWN"] += 1
            if kind == "ours" and severity in BLOCKING_SEVERITIES and vuln.get("FixedVersion"):
                blocking.append(
                    f"{vuln.get('VulnerabilityID')} {severity} {vuln.get('PkgName')} "
                    f"{vuln.get('InstalledVersion')} (fixed in {vuln['FixedVersion']})"
                )
        for secret in result.get("Secrets") or []:
            secrets += 1
            # Trivy masks the value in Match; the lines around it are dropped entirely.
            secret.pop("Code", None)
            if kind in NO_SECRETS:
                blocking.append(
                    f"secret {secret.get('RuleID')} ({secret.get('Severity')}) in {where} "
                    f"line {secret.get('StartLine')}"
                )
    found = secrets + sum(counts.values())
    result = "blocks" if blocking else ("report only" if kind == "third-party" and found else "ok")
    return {
        "name": name,
        "kind": kind,
        "result": result,
        "counts": {**counts, "SECRETS": secrets},
        "blocking": blocking,
        "trivy": report,
    }


def report(args: argparse.Namespace) -> int:
    targets = []
    for kind, name, path in args.target:
        if kind not in ("ours", "third-party", "git"):
            print(f"error: unknown kind {kind} (ours, third-party or git)", file=sys.stderr)
            return 2
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"error: cannot read the Trivy report for {name}: {exc}", file=sys.stderr)
            return 2
        targets.append(summarize(kind, name, data))
    for name in args.skipped:
        targets.append({"name": name, "kind": "third-party", "result": "skipped"})

    width = max([len("TARGET"), *(len(t["name"]) for t in targets)])
    columns = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "SECRETS")
    print(f"{'TARGET':<{width}}  {'KIND':<11}  " + "  ".join(columns) + "  RESULT")
    for t in targets:
        if t["result"] == "skipped":
            cells = ["-".rjust(len(c)) for c in columns]
            result = SKIPPED_NOTE
        else:
            cells = [str(t["counts"][c]).rjust(len(c)) for c in columns]
            result = t["result"]
        print(f"{t['name']:<{width}}  {t['kind']:<11}  " + "  ".join(cells) + f"  {result}")

    blocking = [
        {"target": t["name"], "kind": t["kind"], "finding": finding}
        for t in targets
        for finding in t.get("blocking", [])
    ]
    if blocking:
        print(
            "\nBlocking (a fixable CRITICAL or HIGH in our images, or a secret in them or in git):"
        )
        for item in blocking:
            print(f"  {item['target']}: {item['finding']}")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "database_updated_at": args.database_date,
                "targets": targets,
                "blocking": blocking,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    count = len(blocking)
    if count:
        verb = "blocks" if count == 1 else "block"
        print(f"\n{count} finding{'s' if count != 1 else ''} {verb}. Report: {out}")
        return 1
    print(f"\nNothing blocks. Report: {out}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check-ignore")
    check.add_argument("file")
    check.add_argument("--today", type=date.fromisoformat, default=None)
    rep = commands.add_parser("report")
    rep.add_argument("--out", required=True)
    rep.add_argument("--database-date", default=None)
    rep.add_argument("--target", nargs=3, action="append", default=[])
    rep.add_argument("--skipped", action="append", default=[])
    args = parser.parse_args()

    if args.command == "check-ignore":
        today = args.today or datetime.now(UTC).date()
        problems = check_ignore(Path(args.file), today)
        for problem in problems:
            print(f"error: {args.file}: {problem}", file=sys.stderr)
        return 1 if problems else 0
    return report(args)


if __name__ == "__main__":
    sys.exit(main())
