"""Command-line reports for task dependency manifests."""

import argparse
import json
import sys

from . import __version__
from .core import ManifestError, analyze, load_manifest


def render_text(report: dict) -> str:
    lines = [f"{report['task_count']} task(s), {report['dependency_count']} dependency edge(s)."]
    for number, stage in enumerate(report["stages"], 1):
        lines.append(f"Stage {number}: {', '.join(stage)}")
    for group in report["cycle_groups"]:
        lines.append(f"Cycle group: {', '.join(group)}")
    if report["blocked"]:
        lines.append(f"Blocked by cycles: {', '.join(report['blocked'])}")
    if report["runnable"]:
        lines.append("All tasks are runnable.")
    else:
        lines.append("Dependency cycles prevent a complete plan.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Find task dependency cycles and plan parallel stages offline.")
    parser.add_argument("manifest", help="path to a UTF-8 JSON task manifest")
    parser.add_argument("--format", choices=("text", "json"), default="text", help="report format (default: text)")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    arguments = parser.parse_args(argv)
    try:
        report = analyze(load_manifest(arguments.manifest)).to_dict()
    except ManifestError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    output = json.dumps(report, indent=2, allow_nan=False) if arguments.format == "json" else render_text(report)
    try:
        print(output)
    except BrokenPipeError:
        return 2
    return 0 if report["runnable"] else 1
