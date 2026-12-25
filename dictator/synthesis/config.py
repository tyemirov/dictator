"""Configuration for speech synthesis engines."""

from __future__ import annotations

from dataclasses import dataclass
import os
import re
from pathlib import Path
from typing import Mapping

DEFAULT_HIGGS_TTS3_SERVER = "/opt/higgs-venv/bin/sgl-omni"
DEFAULT_HIGGS_TTS3_DATA_ROOT = "~/.cache/huggingface/dictator"
DEFAULT_HIGGS_TTS3_KV_CACHE_SIZE = "512MiB"
DEFAULT_SILERO_RU_MODEL_URL = "https://models.silero.ai/models/tts/ru/v5_6_ru.pt"
DEFAULT_SILERO_RU_MODEL_SHA256 = "04cc9b1d08ce38bcaa9d02c488d80d3e6806d17f7eaa7c95982f36a3cbf50b2e"
DEFAULT_SILERO_RU_MODEL_FILENAME = "v5_6_ru.pt"
DEFAULT_SILERO_RU_DEFAULT_SPEAKER = "baya"
DEFAULT_SILERO_RU_SAMPLE_RATE = 24_000
# Silero fails when one chunk gives more than 62.5 seconds of speech. The slowest voice needs 47 seconds for 600 characters.
DEFAULT_SILERO_RU_TEXT_CHAR_BUDGET = 600
DEFAULT_POCKET_TTS_MAX_WORKERS = 4

HIGGS_TTS3_SERVER_ENV = "DICTATOR_HIGGS_TTS3_SERVER"
HIGGS_TTS3_DATA_ROOT_ENV = "DICTATOR_HIGGS_TTS3_DATA_ROOT"
HIGGS_TTS3_KV_CACHE_SIZE_ENV = "DICTATOR_HIGGS_TTS3_KV_CACHE_SIZE"
MODEL_ROOT_ENV = "DICTATOR_MODEL_ROOT"
SILERO_RU_MODEL_PATH_ENV = "DICTATOR_SILERO_RU_MODEL_PATH"
SILERO_RU_MODEL_URL_ENV = "DICTATOR_SILERO_RU_MODEL_URL"
SILERO_RU_MODEL_SHA256_ENV = "DICTATOR_SILERO_RU_MODEL_SHA256"
SILERO_RU_DEFAULT_SPEAKER_ENV = "DICTATOR_SILERO_RU_DEFAULT_SPEAKER"
SILERO_RU_SAMPLE_RATE_ENV = "DICTATOR_SILERO_RU_SAMPLE_RATE"
SILERO_RU_TEXT_CHAR_BUDGET_ENV = "DICTATOR_SILERO_RU_TEXT_CHAR_BUDGET"
POCKET_TTS_MAX_WORKERS_ENV = "DICTATOR_POCKET_TTS_MAX_WORKERS"


def _positive_int_from_env(
    source: Mapping[str, str],
    env_name: str,
    default: int,
) -> int:
    raw_value = source.get(env_name, "").strip()
    if not raw_value:
        return default
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise ValueError(f"{env_name} must be a positive integer") from exc
    if value <= 0:
        raise ValueError(f"{env_name} must be a positive integer")
    return value


def _memory_size_from_env(source: Mapping[str, str], env_name: str, default: str) -> str:
    value = source.get(env_name, "").strip() or default
    if re.fullmatch(r"[1-9]\d*(MiB|GiB)", value) is None:
        raise ValueError(f"{env_name} must be a memory size such as 900MiB or 1GiB")
    return value


def _model_root_path(source: Mapping[str, str], *parts: str) -> str:
    model_root = source.get(MODEL_ROOT_ENV, "").strip()
    if not model_root:
        return ""
    return str(os.path.join(model_root, *parts))


@dataclass(frozen=True)
class SynthesisConfig:
    """Runtime synthesis model configuration."""

    higgs_tts3_server: str = DEFAULT_HIGGS_TTS3_SERVER
    # The model files and the compiled GPU code. In the container, this directory is in the Hugging Face volume.
    higgs_tts3_data_root: str = DEFAULT_HIGGS_TTS3_DATA_ROOT
    higgs_tts3_kv_cache_size: str = DEFAULT_HIGGS_TTS3_KV_CACHE_SIZE
    silero_ru_model_path: str = ""
    silero_ru_model_url: str = DEFAULT_SILERO_RU_MODEL_URL
    silero_ru_model_sha256: str = DEFAULT_SILERO_RU_MODEL_SHA256
    silero_ru_default_speaker: str = DEFAULT_SILERO_RU_DEFAULT_SPEAKER
    silero_ru_sample_rate: int = DEFAULT_SILERO_RU_SAMPLE_RATE
    silero_ru_text_char_budget: int = DEFAULT_SILERO_RU_TEXT_CHAR_BUDGET
    pocket_tts_model_root: str = ""
    pocket_tts_max_workers: int = DEFAULT_POCKET_TTS_MAX_WORKERS

    @property
    def higgs_tts3_model_directory(self) -> Path:
        return Path(self.higgs_tts3_data_root).expanduser() / "higgs-tts-3-4b"

    @property
    def higgs_tts3_cache_directory(self) -> Path:
        return Path(self.higgs_tts3_data_root).expanduser() / "higgs-tts-3-cache"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "SynthesisConfig":
        source = dict(os.environ if env is None else env)
        silero_ru_model_path = (
            source.get(SILERO_RU_MODEL_PATH_ENV, "").strip()
            or _model_root_path(source, "silero", DEFAULT_SILERO_RU_MODEL_FILENAME)
        )
        return cls(
            higgs_tts3_server=source.get(HIGGS_TTS3_SERVER_ENV, "").strip() or DEFAULT_HIGGS_TTS3_SERVER,
            higgs_tts3_data_root=source.get(HIGGS_TTS3_DATA_ROOT_ENV, "").strip() or DEFAULT_HIGGS_TTS3_DATA_ROOT,
            higgs_tts3_kv_cache_size=_memory_size_from_env(
                source,
                HIGGS_TTS3_KV_CACHE_SIZE_ENV,
                DEFAULT_HIGGS_TTS3_KV_CACHE_SIZE,
            ),
            silero_ru_model_path=silero_ru_model_path,
            silero_ru_model_url=source.get(SILERO_RU_MODEL_URL_ENV, DEFAULT_SILERO_RU_MODEL_URL).strip()
            or DEFAULT_SILERO_RU_MODEL_URL,
            silero_ru_model_sha256=source.get(
                SILERO_RU_MODEL_SHA256_ENV,
                DEFAULT_SILERO_RU_MODEL_SHA256,
            ).strip()
            or DEFAULT_SILERO_RU_MODEL_SHA256,
            silero_ru_default_speaker=source.get(
                SILERO_RU_DEFAULT_SPEAKER_ENV,
                DEFAULT_SILERO_RU_DEFAULT_SPEAKER,
            ).strip()
            or DEFAULT_SILERO_RU_DEFAULT_SPEAKER,
            silero_ru_sample_rate=_positive_int_from_env(
                source,
                SILERO_RU_SAMPLE_RATE_ENV,
                DEFAULT_SILERO_RU_SAMPLE_RATE,
            ),
            silero_ru_text_char_budget=_positive_int_from_env(
                source,
                SILERO_RU_TEXT_CHAR_BUDGET_ENV,
                DEFAULT_SILERO_RU_TEXT_CHAR_BUDGET,
            ),
            pocket_tts_model_root=_model_root_path(source, "pocket_tts"),
            pocket_tts_max_workers=_positive_int_from_env(
                source,
                POCKET_TTS_MAX_WORKERS_ENV,
                DEFAULT_POCKET_TTS_MAX_WORKERS,
            ),
        )
