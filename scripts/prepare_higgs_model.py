#!/usr/bin/env python3
"""Install the pinned Higgs TTS 3 model in the model cache volume and compile its GPU code.

Run it in the Dictator GPU image before the first Higgs request:

  docker compose run --rm dictator python scripts/prepare_higgs_model.py

The download is 8.7 GB. The first start of the model server compiles GPU code and takes up to
6 minutes. Later starts use the compiled code. Read dictator/synthesis/higgs/NOTICE.md first.
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dictator.runtime.errors import DependencyError  # noqa: E402
from dictator.synthesis.config import SynthesisConfig  # noqa: E402
from dictator.synthesis.higgs.backend import start_server  # noqa: E402
from dictator.synthesis.higgs.files import ModelFile, model_files, verify_model_files  # noqa: E402


def install_model(directory: Path, files: tuple[ModelFile, ...]) -> None:
    """Download each file that is missing or damaged. Then verify it."""
    import torch

    directory.mkdir(parents=True, exist_ok=True)
    for pinned in files:
        try:
            verify_model_files(directory, (pinned,))
        except DependencyError:
            logging.info("downloading %s", pinned.url)
            torch.hub.download_url_to_file(pinned.url, str(directory / pinned.name))
            verify_model_files(directory, (pinned,))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--download-only", action="store_true", help="Do not start the model server.")
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(message)s", datefmt="%H:%M:%S")
    config = SynthesisConfig.from_env()
    install_model(config.higgs_tts3_model_directory, model_files())
    logging.info("the model files in %s are correct", config.higgs_tts3_model_directory)
    if not arguments.download_only:
        start_server(
            Path(config.higgs_tts3_server),
            config.higgs_tts3_model_directory,
            config.higgs_tts3_cache_directory,
            config.higgs_tts3_kv_cache_size,
        ).close()
        logging.info("the model server started and its GPU code is in %s", config.higgs_tts3_cache_directory)


if __name__ == "__main__":  # pragma: no cover
    main()
