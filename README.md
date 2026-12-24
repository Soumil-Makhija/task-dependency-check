# Task Dependency Check

Find circular task dependencies before starting a build, release checklist or
batch workflow. Give the tool a JSON manifest and get deterministic execution
stages, cycle groups and tasks held up by those cycles. It reads local files and
never executes tasks. Python 3.11+, with no runtime dependencies.

## Install and try

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/task-dependency-check examples/pipeline.json --format json
```

On Windows, use `.venv\Scripts\python.exe` and
`.venv\Scripts\task-dependency-check.exe`. After installation, you can also run
`python -m task_dependency_check` with the same arguments.

The pipeline example exits **0** and reports:

```json
{
  "schema_version": 1,
  "runnable": true,
  "task_count": 5,
  "dependency_count": 4,
  "stages": [["fetch", "lint"], ["build"], ["test"], ["package"]],
  "cycle_groups": [],
  "blocked": []
}
```

Omit `--format json` for a human-readable report:

```sh
task-dependency-check examples/pipeline.json
task-dependency-check examples/cycle.json --format json
```

The cycle example exits **1**. `compile` and `test` form a cycle; `publish` is
blocked by that cycle. The independent `docs` task still appears in the first
stage. Exit **2** means invalid arguments, malformed input or an I/O error.

## Manifest format

```json
{
  "tasks": [
    {"id": "lint"},
    {"id": "build", "needs": ["lint"]}
  ]
}
```

- The root must contain exactly `tasks`, an array of task objects. Each task has
  an `id` and an optional `needs` array, which defaults to empty. Unknown fields
  are errors.
- IDs are unique, case-sensitive ASCII strings matching
  `[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}`. They are not trimmed or normalized.
- Each dependency must identify an existing task. Duplicate dependencies are
  errors. A task depending on itself is a valid input that reports a cycle.
- Files must be UTF-8 JSON; an initial UTF-8 BOM is accepted. Duplicate JSON
  keys and nonfinite numeric constants are rejected.
- Limits are 1 MiB per file, 1,000 tasks and 10,000 dependency edges. An empty
  task list is valid and returns an empty plan.

## How to read a plan

Each stage contains every currently ready task, sorted by ID. A task appears only
after all its dependencies appeared in earlier stages. Task and dependency order
in the manifest do not affect the report. Stages express precedence: tasks in a
stage *may* run together if your executor has enough resources. The tool does not
schedule workers, estimate durations or account for resource limits.

`cycle_groups` lists strongly connected components containing a cycle. Group
members and the groups themselves are sorted; a self-dependency forms a one-task
group. `blocked` lists tasks held up by cycles, excluding the cycle members.
Stages include all runnable work even when another part of the graph has a cycle.
`runnable` is true only when the entire manifest can run.

JSON reports use schema version 1 and the fields shown above. `dependency_count`
counts declared dependency edges. No files are modified.

## Development and limits

```sh
python -m pip install .
python -m unittest discover -s tests -v
python -m pip check
```

GitHub Actions checks installation and tests on Linux and Windows with Python
3.11 and 3.14. For source-only tests, set `PYTHONPATH=src`.

Use stable, regular local files. Symlinks are followed; there is no concurrent
writer snapshot guarantee. The tool validates this manifest format, not task
commands or their behavior. Conditional dependencies, optional tasks, retries,
durations and actual command execution are outside this milestone.
