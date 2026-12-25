#!/usr/bin/env python3
"""Generate or check Python bindings from the pinned Speech v1 contract."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = Path("dictator/speech/v1")
OUTPUT = ROOT / PACKAGE
SCHEMA_COMMIT = "2f45786665c30c039be084ce57df7136a6545625"  # F006 and I011: Higgs TTS 3


def extract_schemas(destination: Path) -> list[str]:
    tree = f"{SCHEMA_COMMIT}:proto/{PACKAGE}"

    def git(*arguments: str) -> bytes:
        return subprocess.check_output(
            ["git", *arguments], cwd=ROOT, env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
        )

    try:
        names = git("ls-tree", "--name-only", tree).decode().splitlines()
        sources = [name for name in names if name.endswith(".proto")]
        if not sources:
            raise SystemExit(f"No Speech v1 schemas in {tree}")
        package = destination / PACKAGE
        package.mkdir(parents=True)
        for name in sources:
            (package / name).write_bytes(git("show", f"{tree}/{name}"))
    except subprocess.CalledProcessError as error:
        raise SystemExit(
            f"Cannot read Speech v1 schemas from {tree}. Run git fetch origin {SCHEMA_COMMIT}."
        ) from error
    return [str(PACKAGE / name) for name in sources]


def binding_names(directory: Path) -> set[str]:
    return {path.name for pattern in ("*_pb2.py", "*_pb2_grpc.py") for path in directory.glob(pattern)}


def binding_drift(expected: Path, actual: Path) -> list[str]:
    generated = binding_names(expected)
    existing = binding_names(actual)
    changed = {
        name for name in generated & existing
        if (expected / name).read_bytes() != (actual / name).read_bytes()
    }
    return sorted(changed | (generated ^ existing))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Report drift without updating the bindings.")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="dictator-proto-") as temporary:
        workspace = Path(temporary)
        sources = extract_schemas(workspace)
        subprocess.run(
            [
                sys.executable, "-m", "grpc_tools.protoc", f"--proto_path={workspace}",
                f"--python_out={workspace}", f"--grpc_python_out={workspace}", *sources,
            ],
            cwd=workspace, check=True,
        )
        generated = workspace / PACKAGE
        differences = binding_drift(generated, OUTPUT)
        if args.check:
            if differences:
                sys.exit(f"Speech bindings differ from {SCHEMA_COMMIT}: {', '.join(differences)}. Run make proto.")
            return 0
        OUTPUT.mkdir(parents=True, exist_ok=True)
        for name in differences:
            source = generated / name
            target = OUTPUT / name
            if source.exists():
                target.write_bytes(source.read_bytes())
            else:
                target.unlink()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
