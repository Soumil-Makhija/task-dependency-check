"""Strict manifest loading and deterministic dependency graph analysis."""

from dataclasses import dataclass
import json
from pathlib import Path
import re

MAX_BYTES = 1_048_576
MAX_TASKS = 1000
MAX_EDGES = 10_000
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}", re.ASCII)


class ManifestError(ValueError):
    """An unreadable or invalid task manifest."""


@dataclass(frozen=True)
class Task:
    id: str
    needs: tuple[str, ...] = ()


@dataclass(frozen=True)
class Plan:
    task_count: int
    dependency_count: int
    stages: tuple[tuple[str, ...], ...]
    cycle_groups: tuple[tuple[str, ...], ...]
    blocked: tuple[str, ...]

    def to_dict(self) -> dict:
        return {
            "schema_version": 1,
            "runnable": not self.cycle_groups,
            "task_count": self.task_count,
            "dependency_count": self.dependency_count,
            "stages": [list(stage) for stage in self.stages],
            "cycle_groups": [list(group) for group in self.cycle_groups],
            "blocked": list(self.blocked),
        }


def parse_manifest(document: object) -> tuple[Task, ...]:
    """Validate a decoded manifest, retaining task order in the returned tuple."""
    if not isinstance(document, dict) or set(document) != {"tasks"}:
        raise ManifestError("manifest must be an object with only a tasks key")
    rows = document["tasks"]
    if not isinstance(rows, list) or len(rows) > MAX_TASKS:
        raise ManifestError(f"tasks must be an array of at most {MAX_TASKS} entries")
    tasks = []
    identities = set()
    edges = 0
    for index, row in enumerate(rows):
        location = f"tasks[{index}]"
        if not isinstance(row, dict) or "id" not in row or set(row) - {"id", "needs"}:
            raise ManifestError(f"{location} requires id and accepts only id and needs")
        identity = row["id"]
        if not isinstance(identity, str) or not _ID.fullmatch(identity):
            raise ManifestError(f"{location}.id must be a 1-100 character ASCII task ID")
        if identity in identities:
            raise ManifestError(f"{location}.id duplicates another task ID")
        identities.add(identity)
        needs = row.get("needs", [])
        if not isinstance(needs, list):
            raise ManifestError(f"{location}.needs must be an array of task IDs")
        seen = set()
        for dependency in needs:
            if not isinstance(dependency, str) or not _ID.fullmatch(dependency):
                raise ManifestError(f"{location}.needs contains an invalid task ID")
            if dependency in seen:
                raise ManifestError(f"{location}.needs contains a duplicate task ID")
            seen.add(dependency)
        edges += len(needs)
        if edges > MAX_EDGES:
            raise ManifestError(f"manifest exceeds {MAX_EDGES} dependency edges")
        tasks.append(Task(identity, tuple(needs)))
    for index, task in enumerate(tasks):
        if any(dependency not in identities for dependency in task.needs):
            raise ManifestError(f"tasks[{index}].needs references an unknown task ID")
    return tuple(tasks)


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ManifestError("JSON contains a duplicate object key")
        result[key] = value
    return result


def _invalid_constant(_value: str) -> None:
    raise ManifestError("JSON contains a non-finite numeric constant")


def load_manifest(path: str | Path) -> tuple[Task, ...]:
    """Load a bounded regular UTF-8 JSON file without including source in errors."""
    path = Path(path)
    try:
        if not path.is_file():
            raise ManifestError("input must be an existing regular file")
        with path.open("rb") as stream:
            content = stream.read(MAX_BYTES + 1)
    except OSError as error:
        raise ManifestError("cannot read input file") from error
    if len(content) > MAX_BYTES:
        raise ManifestError(f"input exceeds {MAX_BYTES} bytes")
    try:
        document = json.loads(
            content.decode("utf-8-sig"),
            object_pairs_hook=_unique_object,
            parse_constant=_invalid_constant,
        )
    except UnicodeDecodeError as error:
        raise ManifestError("input must use UTF-8 encoding") from error
    except json.JSONDecodeError as error:
        raise ManifestError(f"invalid JSON at line {error.lineno}, column {error.colno}") from error
    except (RecursionError, ValueError) as error:
        if isinstance(error, ManifestError):
            raise
        raise ManifestError("JSON nesting or numeric value exceeds parser limits") from error
    return parse_manifest(document)


def _cycle_groups(needs: dict[str, tuple[str, ...]], dependents: dict[str, list[str]]) -> tuple:
    """Iterative Kosaraju traversal avoids recursion limits for long chains."""
    visited = set()
    finish = []
    for start in sorted(needs):
        if start in visited:
            continue
        visited.add(start)
        stack = [(start, iter(needs[start]))]
        while stack:
            node, children = stack[-1]
            child = next(children, None)
            if child is None:
                finish.append(node)
                stack.pop()
            elif child not in visited:
                visited.add(child)
                stack.append((child, iter(needs[child])))
    visited.clear()
    groups = []
    for start in reversed(finish):
        if start in visited:
            continue
        group = []
        pending = [start]
        visited.add(start)
        while pending:
            node = pending.pop()
            group.append(node)
            for child in dependents[node]:
                if child not in visited:
                    visited.add(child)
                    pending.append(child)
        if len(group) > 1 or start in needs[start]:
            groups.append(tuple(sorted(group)))
    return tuple(sorted(groups))


def analyze(tasks: tuple[Task, ...]) -> Plan:
    """Analyze validated Task instances. Stages express precedence, not execution."""
    # Reuse schema validation to make direct Python calls obey the CLI's contract.
    tasks = parse_manifest({"tasks": [{"id": task.id, "needs": list(task.needs)} for task in tasks]})
    needs = {task.id: task.needs for task in tasks}
    dependents = {identity: [] for identity in needs}
    counts = {identity: len(dependencies) for identity, dependencies in needs.items()}
    for identity, dependencies in needs.items():
        for dependency in dependencies:
            dependents[dependency].append(identity)
    ready = sorted(identity for identity, count in counts.items() if count == 0)
    stages = []
    completed = set()
    while ready:
        stages.append(tuple(ready))
        completed.update(ready)
        next_ready = []
        for identity in ready:
            for dependent in dependents[identity]:
                counts[dependent] -= 1
                if counts[dependent] == 0:
                    next_ready.append(dependent)
        ready = sorted(next_ready)
    groups = _cycle_groups(needs, dependents)
    cyclic = {identity for group in groups for identity in group}
    blocked = tuple(sorted(set(needs) - completed - cyclic))
    return Plan(len(tasks), sum(len(task.needs) for task in tasks), tuple(stages), groups, blocked)
