#!/usr/bin/env python3
"""Generate or check Python bindings from the local Speech v1 contract."""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = Path("dictator/speech/v1")
OUTPUT = ROOT / PACKAGE
SOURCE = ROOT / "proto"


def schema_names() -> list[str]:
    package = SOURCE / PACKAGE
    if not package.is_dir():
        raise SystemExit(f"Missing Speech v1 schema directory: {package}")
    sources = sorted(str(path.relative_to(SOURCE)) for path in package.glob("*.proto"))
    if not sources:
        raise SystemExit(f"No Speech v1 schemas in {package}")
    return sources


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
        sources = schema_names()
        subprocess.run(
            [
                sys.executable, "-m", "grpc_tools.protoc", f"--proto_path={SOURCE}",
                f"--python_out={workspace}", f"--grpc_python_out={workspace}", *sources,
            ],
            cwd=workspace, check=True,
        )
        generated = workspace / PACKAGE
        differences = binding_drift(generated, OUTPUT)
        if args.check:
            if differences:
                sys.exit(f"Speech bindings differ from {SOURCE / PACKAGE}: {', '.join(differences)}. Run make proto.")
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
