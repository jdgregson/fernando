import argparse
import os
import subprocess
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    paths = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    )
    sources = [
        path
        for raw in paths.split(b"\0")
        if raw
        and (path := Path(os.fsdecode(raw))).suffix in {".py", ".js", ".cjs", ".mjs"}
        and path.is_file()
        and not path.is_symlink()
    ]
    python = [path for path in sources if path.suffix == ".py"]
    javascript = [path for path in sources if path.suffix != ".py"]
    ruff = ["venv/bin/ruff", "format"]
    if args.check:
        ruff.append("--check")
    python_result = subprocess.run([*ruff, "--", *python])
    js_result = subprocess.run(
        [
            "node_modules/.bin/prettier",
            "--check" if args.check else "--write",
            "--ignore-path",
            ".prettierignore",
            "--log-level",
            "warn",
            "--",
            *javascript,
        ]
    )
    raise SystemExit(python_result.returncode or js_result.returncode)


if __name__ == "__main__":
    main()
