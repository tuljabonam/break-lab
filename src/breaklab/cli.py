"""CLI for recorded and local API compatibility checks."""
import argparse
import json
from pathlib import Path

from .core import compare_recordings, compare_specs
from .live import compare_local_servers
from .workflows import workflow_report


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _demo():
    def page(cursor, ids, next_cursor):
        return {"request_cursor": cursor, "status": 200,
                "body": {"items": [{"id": i} for i in ids], "next_cursor": next_cursor}}

    old = [page(None, ["A", "B"], "old-2"), page("old-2", ["C", "D"], None)]
    clean = [page(None, ["A", "B", "C"], "new-2"), page("new-2", ["D"], None)]
    regressed = [page(None, ["A", "B"], "new-2"), page("new-2", ["C"], None)]

    def compare(new):
        return workflow_report({"scenarios": [{"id": "synthetic-catalog",
                                                "old": {"pages": old}, "new": {"pages": new}}]})

    clean_report, regressed_report = compare(clean), compare(regressed)
    findings = regressed_report["findings"]
    passed = (not clean_report["findings"] and len(findings) == 1
              and findings[0]["code"] == "workflow.items_missing"
              and regressed_report["scenarios"][0]["missing_item_occurrences"] == 1)
    return {"demo_passed": passed, "clean_control": clean_report, "regression": regressed_report}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="breaklab", description="Find API compatibility regressions")
    sub = parser.add_subparsers(dest="command", required=True)
    spec = sub.add_parser("spec-diff", help="Compare selected OpenAPI 3.x changes")
    spec.add_argument("old")
    spec.add_argument("new")
    recording = sub.add_parser("recording-diff", help="Compare sanitized recorded responses")
    recording.add_argument("recordings")
    recording.add_argument("--ignore-rules")
    flow = sub.add_parser("workflow-diff", help="Compare complete recorded cursor chains offline")
    flow.add_argument("scenarios", help="JSON file with old/new cursor-chain recordings")
    live = sub.add_parser("local-workflow-run", help="Compare two literal loopback HTTP servers using GET")
    live.add_argument("old_base")
    live.add_argument("new_base")
    live.add_argument("config")
    demo = sub.add_parser("demo", help="Verify a clean case and a synthetic missing-record regression")
    for command in (spec, recording, flow, live, demo):
        command.add_argument("--output", help="Save the JSON report to a file")
    args = parser.parse_args(argv)
    try:
        if args.command == "demo":
            output = _demo()
            exit_code = 0 if output["demo_passed"] else 1
        elif args.command in ("local-workflow-run", "workflow-diff"):
            if args.command == "local-workflow-run":
                output = compare_local_servers(args.old_base, args.new_base, _read(args.config))
            else:
                output = workflow_report(_read(args.scenarios))
            exit_code = 2 if output["breaking_count"] else 0
        else:
            if args.command == "spec-diff":
                findings = compare_specs(_read(args.old), _read(args.new))
            else:
                findings = compare_recordings(_read(args.recordings),
                                              _read(args.ignore_rules) if args.ignore_rules else [])
            output = {"breaking_count": sum(f["severity"] == "breaking" for f in findings), "findings": findings}
            exit_code = 2 if output["breaking_count"] else 0
        as_json = json.dumps(output, indent=2)
        if args.output:
            Path(args.output).write_text(as_json + "\n", encoding="utf-8")
        print(as_json)
        return exit_code
    except (ValueError, TypeError, AttributeError, KeyError, OSError) as err:
        parser.exit(1, f"breaklab error: {err}\n")


if __name__ == "__main__":
    raise SystemExit(main())
