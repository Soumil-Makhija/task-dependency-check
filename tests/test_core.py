"""Manifest boundaries and independently checked dependency planning."""

import dataclasses
import json
from pathlib import Path
import random
import tempfile
import unittest

from task_dependency_check.core import (
    MAX_BYTES,
    MAX_EDGES,
    MAX_TASKS,
    ManifestError,
    Task,
    analyze,
    load_manifest,
    parse_manifest,
)


def manifest(*rows):
    return {"tasks": list(rows)}


def plan(rows):
    return analyze(parse_manifest({"tasks": rows})).to_dict()


def oracle(needs):
    """Find SCCs by transitive closure, then rank the unaffected DAG."""
    names = sorted(needs)
    reachable = {name: set(needs[name]) for name in names}
    for middle in names:
        for source in names:
            if middle in reachable[source]:
                reachable[source].update(reachable[middle])
    cyclic = {name for name in names if name in reachable[name]}
    groups = set()
    for name in cyclic:
        groups.add(tuple(other for other in names
                         if other in cyclic and other in reachable[name]
                         and name in reachable[other]))
    blocked = [name for name in names if name not in cyclic
               and reachable[name] & cyclic]
    excluded = cyclic | set(blocked)
    levels = {}

    def rank(name):
        if name not in levels:
            levels[name] = 0 if not needs[name] else 1 + max(
                rank(dependency) for dependency in needs[name])
        return levels[name]

    for name in names:
        if name not in excluded:
            rank(name)
    stages = [[name for name in names if levels.get(name) == level]
              for level in range(max(levels.values(), default=-1) + 1)]
    return {
        "schema_version": 1,
        "runnable": not excluded,
        "task_count": len(names),
        "dependency_count": sum(map(len, needs.values())),
        "stages": stages,
        "cycle_groups": [list(group) for group in sorted(groups)],
        "blocked": blocked,
    }


class ManifestTests(unittest.TestCase):
    def test_optional_needs_and_input_order(self):
        tasks = parse_manifest(manifest({"id": "z"}, {"id": "A", "needs": ["z"]}))
        self.assertEqual(tasks, (Task("z", ()), Task("A", ("z",))))
        self.assertIsInstance(tasks, tuple)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            tasks[0].id = "changed"

    def test_id_alphabet_case_and_maximum_length(self):
        ids = ["a", "A", "0", "a_B.c:d-e", "x" * 100]
        self.assertEqual([task.id for task in parse_manifest(
            {"tasks": [{"id": name} for name in ids]})], ids)

    def test_invalid_shapes_and_identifiers(self):
        cases = [None, [], 1, "tasks", {}, {"tasks": [], "extra": True},
                 {"tasks": {}}, {"tasks": None}, {"tasks": "abc"}]
        cases += [manifest(row) for row in [None, [], "a", {},
                  {"id": "a", "extra": 1}, {"needs": []},
                  {"id": "a", "needs": None}, {"id": "a", "needs": "b"},
                  {"id": "a", "needs": ("a",)}, {"id": "a", "needs": [1]}]]
        cases += [manifest({"id": value}) for value in [
            None, True, 1, "", " a", "a ", "-a", "_a", ".a", ":a", "a/b",
            "a\\b", "a\nb", "é", "x" * 101]]
        for document in cases:
            with self.subTest(document=document):
                with self.assertRaises(ManifestError):
                    parse_manifest(document)

    def test_duplicate_ids_references_and_unknown_references(self):
        cases = [
            manifest({"id": "a"}, {"id": "a"}),
            manifest({"id": "a", "needs": ["b"]}),
            manifest({"id": "a", "needs": ["A"]}),
            manifest({"id": "a", "needs": ["a", "a"]}),
            manifest({"id": "a", "needs": ["bad/id"]}),
        ]
        for document in cases:
            with self.subTest(document=document):
                with self.assertRaises(ManifestError):
                    parse_manifest(document)

    def test_task_limit(self):
        rows = [{"id": f"task-{index}"} for index in range(MAX_TASKS)]
        self.assertEqual(len(parse_manifest({"tasks": rows})), MAX_TASKS)
        with self.assertRaises(ManifestError):
            parse_manifest({"tasks": rows + [{"id": "extra"}]})

    def test_edge_limit_includes_self_references(self):
        self.assertEqual(MAX_EDGES, 10000)
        names = [f"task-{index}" for index in range(100)]
        rows = [{"id": name, "needs": names} for name in names]
        self.assertEqual(sum(len(task.needs) for task in parse_manifest(
            {"tasks": rows})), MAX_EDGES)
        with self.assertRaises(ManifestError):
            parse_manifest({"tasks": rows + [{"id": "extra", "needs": names}]})

    def test_load_utf8_bom_and_missing_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "tasks.json"
            path.write_bytes(b'\xef\xbb\xbf{"tasks":[{"id":"build"}]}')
            self.assertEqual(load_manifest(path), (Task("build", ()),))
            with self.assertRaises(ManifestError):
                load_manifest(path.with_name("missing.json"))
            with self.assertRaises(ManifestError):
                load_manifest(Path(temporary))

    def test_json_rejections(self):
        contents = [
            b'{"tasks": [], "tasks": []}',
            b'{"tasks": [{"id": "a", "id": "b"}]}',
            b'{"tasks": [{"id": "a", "needs": [], "needs": []}]}',
            b'{"tasks": [], "extra": NaN}',
            b'{"tasks": [], "extra": Infinity}',
            b'{"tasks": [], "extra": -Infinity}',
            b'{"tasks": [],}', b'{"tasks": []} trailing', b'\xff', b'',
            b'{"tasks":' + b'[' * 1500 + b']' * 1500 + b'}',
        ]
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "tasks.json"
            for content in contents:
                with self.subTest(content=content):
                    path.write_bytes(content)
                    with self.assertRaises(ManifestError):
                        load_manifest(path)

    def test_file_size_boundary(self):
        self.assertEqual(MAX_BYTES, 1048576)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "tasks.json"
            content = b'{"tasks": []}'
            path.write_bytes(content + b" " * (MAX_BYTES - len(content)))
            self.assertEqual(load_manifest(path), ())
            path.write_bytes(content + b" " * (MAX_BYTES + 1 - len(content)))
            with self.assertRaises(ManifestError):
                load_manifest(path)


class PlannerTests(unittest.TestCase):
    def test_empty_graph(self):
        self.assertEqual(plan([]), oracle({}))

    def test_parallel_waves_wait_for_all_dependencies(self):
        needs = {"release": ["test", "docs"], "test": ["build"],
                 "docs": [], "build": ["fetch"], "fetch": [], "lint": []}
        result = plan([{"id": name, "needs": dependencies}
                       for name, dependencies in needs.items()])
        self.assertEqual(result, oracle(needs))
        self.assertEqual(result["stages"], [
            ["docs", "fetch", "lint"], ["build"], ["test"], ["release"]])

    def test_actual_cycles_separate_from_blocked_descendants(self):
        needs = {"a": ["b", "setup"], "b": ["a"], "self": ["self"],
                 "setup": [], "waiting": ["b", "self"],
                 "downstream": ["waiting"], "independent": [],
                 "ready": ["setup"]}
        result = plan([{"id": name, "needs": dependencies}
                       for name, dependencies in needs.items()])
        self.assertEqual(result, oracle(needs))
        self.assertEqual(result["cycle_groups"], [["a", "b"], ["self"]])
        self.assertEqual(result["blocked"], ["downstream", "waiting"])
        self.assertEqual(result["stages"], [["independent", "setup"], ["ready"]])

    def test_cycle_groups_do_not_merge_one_way_connections(self):
        needs = {"a": ["b"], "b": ["a", "c"], "c": ["d"], "d": ["c"]}
        self.assertEqual(plan([{"id": name, "needs": deps}
                               for name, deps in needs.items()]), oracle(needs))

    def test_input_and_dependency_order_do_not_affect_report(self):
        rows = [{"id": "z", "needs": ["a", "B"]},
                {"id": "a"}, {"id": "B"}, {"id": "self", "needs": ["self"]}]
        expected = plan(rows)
        reversed_rows = [dict(row, needs=list(reversed(row.get("needs", []))))
                         for row in reversed(rows)]
        self.assertEqual(plan(reversed_rows), expected)

    def test_long_chain_uses_no_python_recursion(self):
        rows = [{"id": f"t{index:04}",
                 "needs": [f"t{index - 1:04}"] if index else []}
                for index in range(MAX_TASKS)]
        result = plan(list(reversed(rows)))
        self.assertTrue(result["runnable"])
        self.assertEqual(result["stages"], [[f"t{index:04}"]
                                            for index in range(MAX_TASKS)])
        self.assertEqual(result["dependency_count"], MAX_TASKS - 1)
        self.assertEqual(result["cycle_groups"], [])
        self.assertEqual(result["blocked"], [])

    def test_seeded_graphs_against_transitive_closure_oracle(self):
        rng = random.Random(20261223)
        for case in range(60):
            names = [f"task-{index}" for index in range(rng.randrange(10))]
            probability = rng.choice([0.0, 0.12, 0.3, 0.7])
            needs = {name: [other for other in names if rng.random() < probability]
                     for name in names}
            rows = [{"id": name, "needs": dependencies.copy()}
                    for name, dependencies in needs.items()]
            rng.shuffle(rows)
            for row in rows:
                rng.shuffle(row["needs"])
            with self.subTest(case=case, needs=needs):
                self.assertEqual(plan(rows), oracle(needs))

    def test_long_cycle_is_one_group_without_recursion(self):
        names = [f"t{index:04}" for index in range(MAX_TASKS)]
        rows = [{"id": name, "needs": [names[(index + 1) % MAX_TASKS]]}
                for index, name in enumerate(names)]
        result = plan(rows)
        self.assertFalse(result["runnable"])
        self.assertEqual(result["cycle_groups"], [names])
        self.assertEqual(result["stages"], [])
        self.assertEqual(result["blocked"], [])


if __name__ == "__main__":
    unittest.main()
