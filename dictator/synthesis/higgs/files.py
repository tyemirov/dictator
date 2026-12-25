"""Pinned model files of Higgs TTS 3."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

from dictator.runtime.errors import DependencyError

CATALOG_PATH = Path(__file__).with_name("catalog.json")


@dataclass(frozen=True)
class ModelFile:
    """One file of the pinned revision. The small files have no published SHA-256 value."""

    name: str
    url: str
    size: int
    sha256: str | None


def model_files(catalog_path: Path = CATALOG_PATH) -> tuple[ModelFile, ...]:
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    base_url = f"https://huggingface.co/{catalog['repository']}/resolve/{catalog['revision']}"
    return tuple(
        ModelFile(name=name, url=f"{base_url}/{name}", size=pinned["size"], sha256=pinned.get("sha256"))
        for name, pinned in catalog["files"].items()
    )


def check_model_files(directory: Path, files: tuple[ModelFile, ...]) -> None:
    """Find a missing or incomplete file. This check is fast, because it does not read the files."""
    for pinned in files:
        path = directory / pinned.name
        if not path.is_file():
            raise DependencyError(
                "dictator.synthesis.higgs_tts3.model_missing",
                f"higgs_tts3 model file is missing: {path}. Run scripts/prepare_higgs_model.py",
            )
        size = path.stat().st_size
        if size != pinned.size:
            raise _damaged(path, f"it has {size} bytes, expected {pinned.size}")


def verify_model_files(directory: Path, files: tuple[ModelFile, ...]) -> None:
    """Compare the installed files with the catalog."""
    check_model_files(directory, files)
    for pinned in files:
        path = directory / pinned.name
        if pinned.sha256 is not None:
            with path.open("rb") as handle:
                digest = hashlib.file_digest(handle, "sha256").hexdigest()
            if digest != pinned.sha256:
                raise _damaged(path, f"it has SHA-256 {digest}, expected {pinned.sha256}")


def _damaged(path: Path, cause: str) -> DependencyError:
    return DependencyError(
        "dictator.synthesis.higgs_tts3.model_damaged", f"higgs_tts3 model file {path} is damaged: {cause}"
    )
