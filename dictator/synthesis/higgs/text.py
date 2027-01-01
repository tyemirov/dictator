"""Text rules of Higgs TTS 3: chunk size, token limit, and control tokens."""

from __future__ import annotations

import re

from dictator.synthesis.models import SynthesisChunk
from dictator.synthesis.text import base_language_code, clean

FRAMES_PER_SECOND = 25
MINIMUM_TOKEN_LIMIT = 200
# In I001, longer chunks lost text.
CHUNK_CHARACTERS = 400
# Normal speech needs approximately 1.6 tokens for each character. More than 4 shows speech that does not end.
TOKENS_PER_CHARACTER = 4
# One character of these scripts is a syllable or a word, so it needs more time than a letter. I001 did not test them.
SYLLABLE_SCRIPT_LANGUAGES = frozenset({"ja", "ko", "zh"})
SYLLABLE_CHUNK_CHARACTERS = 130
SYLLABLE_TOKENS_PER_CHARACTER = 12

_CONTROL_TOKEN = "<|"
_SENTENCE_BREAK = re.compile(r"""(?<=[.!?…])\s+|(?<=[.!?…]["”'’»)])\s+|(?<=[。！？])(?![」』”])\s*|(?<=[。！？][」』”])\s*""")
_CLAUSE_END = re.compile(r"[,;:—](?=\s)|[、，；：]")


def has_control_token(text: str) -> bool:
    """Tell whether the model can read a part of the text as a control token such as `<|emotion:anger|>`."""
    normalized = clean(text)
    return _CONTROL_TOKEN in normalized or "|>" in normalized


def chunk_characters(language: str) -> int:
    return SYLLABLE_CHUNK_CHARACTERS if base_language_code(language) in SYLLABLE_SCRIPT_LANGUAGES else CHUNK_CHARACTERS


def token_limit(language: str, text: str) -> int:
    """Return the number of audio tokens after which the speech of a chunk is a defect."""
    dense = base_language_code(language) in SYLLABLE_SCRIPT_LANGUAGES
    return max(MINIMUM_TOKEN_LIMIT, len(text) * (SYLLABLE_TOKENS_PER_CHARACTER if dense else TOKENS_PER_CHARACTER))


def _parts(sentence: str, limit: int) -> list[str]:
    """Split a sentence that is longer than one chunk after a clause, else at a space, else at the limit."""
    parts = []
    while len(sentence) > limit:
        window = sentence[: limit + 1]
        clause_ends = [match.end() for match in _CLAUSE_END.finditer(window) if match.end() <= limit]
        end = clause_ends[-1] if clause_ends else window.rfind(" ")
        if end <= 0:
            end = limit
        parts.append(sentence[:end].strip())
        sentence = sentence[end:].strip()
    return [*parts, sentence] if sentence else parts


def pack_chunks(language: str, text: str) -> tuple[SynthesisChunk, ...]:
    """Join complete sentences into chunks that are not longer than the limit of the language."""
    limit = chunk_characters(language)
    chunks: list[list[str]] = []
    for sentence in filter(None, _SENTENCE_BREAK.split(text.strip())):
        for part in _parts(sentence, limit):
            if chunks and len(" ".join([*chunks[-1], part])) <= limit:
                chunks[-1].append(part)
            else:
                chunks.append([part])
    return tuple(SynthesisChunk.from_units(units) for units in chunks)
