"""The explicit Higgs TTS 3 target grammar. See docs/higgs-controls-v1.json."""

from __future__ import annotations

from collections.abc import Iterator
import re

import regex

from dictator.runtime import ValidationError
from dictator.synthesis.models import SynthesisChunk
from dictator.synthesis.pocket.text import has_speech
from dictator.synthesis.text import clean

from .text import chunk_characters, has_control_token

# Each sentence can use one delivery value from each group. Pauses and sounds are inline.
TOKEN_GROUPS = {
    f"{family}:{value}": group
    for family, group, values in (
        ("emotion", "emotion", "affection amusement anger arousal awe bitterness confusion contemplation "
         "contentment determination disgust elation enthusiasm fear helplessness longing pride relief sadness "
         "shame surprise"),
        ("style", "style", "singing shouting whispering"),
        ("prosody", "speed", "speed_very_slow speed_slow speed_fast speed_very_fast"),
        ("prosody", "pitch", "pitch_low pitch_high"),
        ("prosody", "expressive", "expressive_high expressive_low"),
        ("prosody", "pause", "pause long_pause"),
        ("sfx", "sound", "cough laughter crying screaming burping humming sigh sniff sneeze"),
    )
    for value in values.split()
}
_TOKEN = re.compile(r"<\|([a-z_]+:[a-z_]+)\|>")
_PAUSES = ("<|prosody:pause|>", "<|prosody:long_pause|>")
_SSML = re.compile(
    r"</?(?:speak|break|prosody|audio|emphasis|lang|lexicon|lookup|mark|meta|metadata|p|phoneme|s|"
    r"say-as|sub|token|voice|w)\b", re.IGNORECASE,
)
# Accept quoted dialogue and scripts that omit the space after a sentence.
_SENTENCE_BREAK = regex.compile(
    r"""(?<=[.!?…](?:["“”'’»）)\]」』]|\h+»)*)(?:(?!\h+»)\s+|(?=<\|))|(?<=[。！？][」』”]*)(?![」』”])\s*"""
)


def _error(code: str, message: str) -> ValidationError:
    return ValidationError(f"dictator.synthesis.higgs_tts3.{code}", message)


def reject_ssml(text: str) -> None:
    if _SSML.search(clean(text)):
        raise _error("ssml_unsupported", "Higgs TTS 3 does not accept SSML")


def reject_control_tokens(field: str, text: str) -> None:
    """Reserve control tokens for the explicit format, including after Unicode cleanup."""
    if has_control_token(text):
        raise _error("control_token_unsupported", f"Higgs control tokens are unsupported in plain {field}")


def require_plain(field: str, text: str) -> None:
    reject_control_tokens(field, text)
    reject_ssml(text)


def spoken_words(text: str) -> str:
    """Remove validated control tags, preserving the written cue and normalizing spaces."""
    return " ".join(_TOKEN.sub("", text).split())


def _delivery_end(sentence: str) -> int:
    """Check a sentence's delivery stack and each inline position, returning the body offset."""
    groups: set[str] = set()
    end = 0
    previous_pause = 0
    for token in _TOKEN.finditer(sentence):
        group = TOKEN_GROUPS.get(token[1])
        if group is None:
            raise _error("control_unknown", "Unknown Higgs TTS 3 control")
        start, stop = token.span()
        if group == "pause":
            if not (sentence[start - 1:start].isspace() or sentence[stop:stop + 1].isspace()):
                raise _error("control_placement", "A pause needs a word boundary")
            if not has_speech(spoken_words(sentence[previous_pause:start])):
                raise _error("control_placement", "A pause must follow a spoken phrase")
            previous_pause = stop
        elif group == "sound":
            if start != end and start != previous_pause and not sentence[start - 1].isspace():
                raise _error("control_placement", "A sound must start at a word boundary")
            if not sentence[stop:stop + 1].isalpha():
                raise _error("control_placement", "Attach a written sound cue directly after its tag")
        else:
            if start != end:
                raise _error("control_placement", "Delivery controls belong at the start of a sentence")
            if group in groups:
                raise _error("control_conflict", f"Use only one {group} control in a sentence")
            groups.add(group)
            end = stop
    if end and (end == len(sentence) or sentence[end].isspace()):
        raise _error("control_placement", "Attach the delivery controls directly to the sentence")
    if previous_pause and not has_speech(spoken_words(sentence[previous_pause:])):
        raise _error("control_placement", "A pause must precede a spoken phrase")
    return end


def _phrases(body: str, limit: int) -> Iterator[tuple[str, str]]:
    """Keep both sides of every pause and each sound with its written cue."""
    words = body.split()
    start = 0
    for index, word in enumerate(words):
        if index + 1 < len(words):
            following = words[index + 1]
            # Punctuation alone (for example a spaced dash) cannot serve as one side of a pause.
            if (
                word.endswith(_PAUSES) or following.startswith(_PAUSES)
                or not has_speech(spoken_words(word)) or not has_speech(spoken_words(following))
            ):
                continue
        phrase = " ".join(words[start:index + 1])
        start = index + 1
        visible = spoken_words(phrase)
        if len(visible) <= limit:
            yield phrase, visible
        elif "<|" in phrase:
            raise _error("control_span_too_long", f"A sound or pause phrase exceeds {limit} characters")
        else:
            # Balance a long unspaced word so terminal punctuation stays with speech.
            count = (len(phrase) + limit - 1) // limit
            width = (len(phrase) + count - 1) // count
            for offset in range(0, len(phrase), width):
                part = phrase[offset:offset + width]
                yield part, part


def _sentence_chunks(sentence: str, limit: int) -> Iterator[SynthesisChunk]:
    end = _delivery_end(sentence)
    prefix = sentence[:end]
    parts: list[str] = []
    words: list[str] = []
    length = 0
    for rendered, visible in _phrases(sentence[end:], limit):
        if parts and length + 1 + len(visible) > limit:
            yield SynthesisChunk.from_text(prefix + " ".join(parts), timeline_text=" ".join(words))
            parts, words, length = [], [], 0
        length += len(visible) + bool(parts)
        parts.append(rendered)
        words.append(visible)
    yield SynthesisChunk.from_text(prefix + " ".join(parts), timeline_text=" ".join(words))


def controlled_chunks(language: str, text: str) -> tuple[SynthesisChunk, ...]:
    """Validate before admission. Bind each target chunk to its control-free timeline."""
    literal = _TOKEN.sub("", text)
    if has_control_token(literal):
        raise _error("control_malformed", "Malformed Higgs TTS 3 control token")
    reject_ssml(literal)
    limit = chunk_characters(language)
    chunks = tuple(
        chunk
        for line in text.splitlines()
        for sentence in _SENTENCE_BREAK.split(line.strip())
        if sentence.strip()
        for chunk in _sentence_chunks(sentence.strip(), limit)
    )
    if not chunks or any(not has_speech(chunk.timeline_text or "") for chunk in chunks):
        raise ValidationError("dictator.grpc.voice.missing_text", "Each sentence needs letters or digits")
    return chunks
