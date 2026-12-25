#!/usr/bin/env python3
"""Measure the GPU memory of each Dictator model (I009).

Run it in a temporary container from the Dictator GPU image while the GPU has free memory. The container
needs the Hugging Face cache volume in which scripts/prepare_higgs_model.py installed the Higgs model:

  python scripts/measure_gpu_memory.py --audio speech.wav --transcript speech.txt --language en \\
    --speaker speaker.wav --speaker-transcript speaker.txt

Each model loads and does one request in its own process. The result is in MiB.

For a model that stays in the main process, the result is the highest memory that torch reserved.
It includes the memory of the request and excludes the CUDA context, which these models share. Use
long audio, because alignment and diarization memory increases with the duration.

For Higgs TTS 3 and Pocket TTS, which have their own processes, the result is the largest decrease
of the free GPU memory. No other program can start or stop work on the GPU during this measurement.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dictator.runtime.gpu_memory import (  # noqa: E402
    HIGGS_TTS3,
    MODEL_NAMES,
    POCKET_TTS,
    WHISPER_SIZES,
    GpuMemoryConfig,
    GpuMemoryCoordinator,
    read_gpu_memory,
)
from dictator.synthesis.models import SynthesisEngine, SynthesisRequest  # noqa: E402

POCKET_TTS_TEXT = "The river moved slowly past the old mill, and the grass was white with frost. " * 6
SILERO_TEXT = "Мила слезе к реке до рассвета, и трава ещё была белой от инея. " * 9


SAMPLE_SECONDS = 0.05
WHISPERX_LANGUAGES = {"base": "en", "large": "ru", "1b": "nn"}  # A language for each model size.


def synthesise(request: SynthesisRequest) -> None:
    """Speak each chunk of a request. Then stop the model process, if the engine has one."""
    from dictator.synthesis.config import SynthesisConfig
    from dictator.synthesis.service import build_synthesis_backends

    # The requirements are the result of this script, so the coordinator must not use them here.
    coordinator = GpuMemoryCoordinator(GpuMemoryConfig(reserve_mib=0, requirements_mib=dict.fromkeys(MODEL_NAMES, 0)))
    session = build_synthesis_backends(SynthesisConfig.from_env(), coordinator)[request.engine].open_session(request)
    try:
        for chunk in session.build_chunks(request.text):
            session.synthesise_chunk(chunk.text)
    finally:
        session.close()
        for pool, loaded_model in coordinator.loaded_models():
            pool.unload_idle_model(loaded_model.handle)


def use_silero(arguments: argparse.Namespace) -> None:
    synthesise(
        SynthesisRequest(
            engine=SynthesisEngine.SILERO_RU, speaker_wav=None, text=SILERO_TEXT, language_code="ru", cap_seconds=None
        )
    )


def use_pocket_tts(arguments: argparse.Namespace) -> None:
    synthesise(
        SynthesisRequest(
            engine=SynthesisEngine.POCKET_TTS, speaker_wav=None, text=POCKET_TTS_TEXT, language_code="en", cap_seconds=None
        )
    )


def use_higgs(arguments: argparse.Namespace) -> None:
    synthesise(
        SynthesisRequest(
            engine=SynthesisEngine.HIGGS_TTS3,
            speaker_wav=arguments.speaker,
            text=arguments.transcript.read_text(encoding="utf-8"),
            language_code=arguments.language,
            cap_seconds=None,
            speaker_transcript_text=arguments.speaker_transcript.read_text(encoding="utf-8"),
        )
    )


def use_whisper(arguments: argparse.Namespace, size: str) -> None:
    from dictator.transcription.service import load_whisper_model, transcribe

    transcribe(arguments.audio, arguments.language, load_whisper_model(size))


def use_whisperx(arguments: argparse.Namespace, language: str) -> None:
    """Load an alignment model and process the complete audio, as WhisperX does. The speech can be in any language."""
    import torch

    from dictator.alignment.whisperx_backend import load_alignment_model, load_whisperx_alignment_modules

    alignment_module, audio_module = load_whisperx_alignment_modules()
    model, metadata = load_alignment_model(language, "cuda", alignment_module)
    waveform = torch.from_numpy(audio_module.load_audio(str(arguments.audio))).unsqueeze(0).to("cuda")
    with torch.inference_mode():
        output = model(waveform)
        torch.log_softmax(output[0] if metadata["type"] == "torchaudio" else output.logits, dim=-1)


def use_pyannote(arguments: argparse.Namespace) -> None:
    from dictator.extraction.service import load_diarization_pipeline

    load_diarization_pipeline()(str(arguments.audio))


def model_uses(arguments: argparse.Namespace) -> dict[str, tuple]:
    """Return the function and arguments for each name in the memory table."""
    return {
        HIGGS_TTS3: (use_higgs, arguments),
        POCKET_TTS: (use_pocket_tts, arguments),
        "silero_ru": (use_silero, arguments),
        **{f"whisper/{size}": (use_whisper, arguments, size) for size in WHISPER_SIZES},
        **{f"whisperx/{size}": (use_whisperx, arguments, language) for size, language in WHISPERX_LANGUAGES.items()},
        "pyannote": (use_pyannote, arguments),
    }


def report_reserved_memory(results, use, *arguments) -> None:
    import torch

    if not torch.cuda.is_available():
        raise SystemExit("the GPU is not available")
    use(*arguments)
    results.put(torch.cuda.max_memory_reserved() // 2**20)


def measure(use, *arguments) -> int:
    """Return the memory that torch reserved. A new process gives the memory back after the measurement."""
    context = multiprocessing.get_context("spawn")
    results = context.SimpleQueue()
    process = context.Process(target=report_reserved_memory, args=(results, use, *arguments))
    process.start()
    process.join()
    require_success(process, use)
    return results.get()


def measure_processes(use, *arguments) -> int:
    """Return the largest decrease of the free GPU memory while a model process does its work."""
    free_before = lowest_free = read_gpu_memory().free_mib
    process = multiprocessing.get_context("spawn").Process(target=use, args=arguments)
    process.start()
    while process.is_alive():
        lowest_free = min(lowest_free, read_gpu_memory().free_mib)
        time.sleep(SAMPLE_SECONDS)
    require_success(process, use)
    return free_before - lowest_free


def require_success(process, use) -> None:
    if process.exitcode != 0:
        raise SystemExit(f"{use.__name__} stopped with code {process.exitcode}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--audio", type=Path, required=True)
    parser.add_argument("--transcript", type=Path, required=True)
    parser.add_argument("--language", default="en")
    parser.add_argument("--speaker", type=Path, required=True, help="Reference audio with recorded consent.")
    parser.add_argument("--speaker-transcript", type=Path, required=True)
    parser.add_argument("--model", action="append", help="A name in the memory table. The default is each name.")
    arguments = parser.parse_args()
    uses = model_uses(arguments)
    for name in arguments.model or uses:
        measurement = measure_processes if name in (HIGGS_TTS3, POCKET_TTS) else measure
        print(json.dumps({"model": name, "mib": measurement(*uses[name])}), flush=True)


if __name__ == "__main__":  # pragma: no cover
    main()
