"""Exercise the installed module and console command outside the checkout."""

import json
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
import tempfile


def main():
    console = Path(sysconfig.get_path("scripts")) / (
        "task-dependency-check.exe" if os.name == "nt" else "task-dependency-check"
    )
    cases = [
        ({"tasks": [{"id": "build", "needs": ["lint"]}, {"id": "lint"}]}, 0, [["lint"], ["build"]]),
        ({"tasks": [{"id": "loop", "needs": ["loop"]}, {"id": "free"}]}, 1, [["free"]]),
        ({"tasks": [{"id": "bad", "needs": ["missing"]}]}, 2, None),
    ]
    checks = 0
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "manifest.json"
        for command in ([sys.executable, "-I", "-m", "task_dependency_check"], [str(console)]):
            for document, expected, stages in cases:
                content = json.dumps(document).encode()
                path.write_bytes(content)
                before = path.stat().st_mtime_ns
                result = subprocess.run(command + [str(path), "--format", "json"],
                                        cwd=directory, capture_output=True, text=True, timeout=10)
                assert result.returncode == expected, (command, result.returncode, result.stderr)
                if stages is not None:
                    assert json.loads(result.stdout)["stages"] == stages
                    assert not result.stderr, result.stderr
                else:
                    assert not result.stdout and "error:" in result.stderr
                assert path.read_bytes() == content and path.stat().st_mtime_ns == before
                checks += 1
    print(f"{checks} installed CLI checks passed outside the checkout; inputs unchanged.")


if __name__ == "__main__":
    main()
