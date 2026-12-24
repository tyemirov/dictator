"""Speech text rules for the Pocket TTS narrator.

The rules reproduce `narrativeChunks` of TellTale F041. Only the spoken copy
gets pause and stress cues. The timeline keeps the words of the author.
"""

from __future__ import annotations

from typing import Sequence
import unicodedata

import regex

from dictator.synthesis.models import SynthesisChunk

# The take of each language was selected by ear. More decode steps give a smoother voice and take more time.
SEEDS = {"en": 626, "fr": 626, "es": 626, "ru": 1}
DECODE_STEPS = {"en": 1, "fr": 1, "es": 1, "ru": 8}
CHUNK_CHARS = 145
SENTENCE_BREAK_CHARS = 46
LONGEST_WORD_CHARS = 120
ACUTE = "\u0301"

_SPEAKABLE = regex.compile(r"[\p{L}\p{N}]")
_CONTROLS = regex.compile(r"[^\P{Cc}\s]")
_PARAGRAPH_BREAK = regex.compile(r"\n\s*\n")
_SENTENCE_END = regex.compile(r"""[.!…]["”'’»)]*\Z""")
_SPOKEN_END = regex.compile(r"""[.!?…]["”'’»)]*\Z""")
# A title before a name ends with a period but never ends a sentence.
_TITLE = regex.compile(r"(?:Mr|Mrs|Ms|Dr|Drs|Prof|St|Mt|Jr|Sr|Sra|Srta|Dra|Mme|Mlle|Capt|Rev)")
_LAST_ABBREVIATION = regex.compile(r"""(?:^|[\s"“«(‘'—])(\p{L}+)\.\Z""")
_INITIAL = regex.compile(r"\p{Lu}")
_SPANISH_QUESTION = regex.compile(r"—?[¿¡]")

# A pause fits after a fronted description of place, before a presentational verb.
_PLACE = {
    language: regex.compile(
        rf"^((?:{prepositions}) [\p{{L}}’' -]{{3,48}}) (?=(?:{verbs}) {article})", regex.IGNORECASE
    )
    for language, prepositions, verbs, article in (
        (
            "en",
            "At|In|Beyond|Near|Behind|Under|Across|Along|On|Inside|Outside|Above|Below",
            "stood|sat|lay|lived|grew|rose|waited|hung|slept",
            "(?:a|an|the) ",
        ),
        ("fr", "À|Au|Aux|Dans|Devant|Derrière|Sur|Sous|Près de", "se dressait|se trouvait|vivait|habitait|il y avait", ""),
        ("es", "En|Al|Ante|Tras|Bajo|Sobre|Junto a|Cerca de", "había|vivía|se alzaba|se encontraba", ""),
    )
}

# The stress dictionary abstains on homographs. A local cue resolves common constructions.
_BEFORE = r"(^|[^\p{L}\p{M}])"
_AFTER = r"(?![\p{L}\p{M}])"
_RUSSIAN_CONTEXT = tuple(
    (regex.compile(_BEFORE + pattern + _AFTER, regex.IGNORECASE), replacement)
    for pattern, replacement in (
        (r"(на краю)()", rf"\1\2{ACUTE}\3"),
        (
            r"((?:краю́?|края|из|посреди|возле|среди|вдоль|около|окраине|опушке) ле)(са)",
            rf"\1\2{ACUTE}\3",
        ),
        (r"((?:с|в|на|по|из|у|к) си)(ней)", rf"\1\2{ACUTE}\3"),
        (
            r"((?:миск[ауи]|чашк[ауи]|бутылк[ауи]|стакан|кувшин|пакет|литр|капля|глоток) молока)()",
            rf"\1\2{ACUTE}\3",
        ),
    )
)


def has_speech(text: str) -> bool:
    """Tell whether the text contains a letter or a digit."""
    return _SPEAKABLE.search(text) is not None


def narrative_chunks(language: str, text: str) -> tuple[SynthesisChunk, ...]:
    """Split text into utterances. A blank line separates paragraphs, and no utterance crosses it."""
    lines = _CONTROLS.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))
    return tuple(
        SynthesisChunk.from_text(_prompt(language, line), timeline_text=line)
        for paragraph in _PARAGRAPH_BREAK.split(lines)
        for line in _paragraph_lines(language, paragraph)
        if has_speech(line)
    )


def _paragraph_lines(language: str, paragraph: str) -> Sequence[str]:
    lines: list[str] = []
    line = ""
    for word in _spoken_words(paragraph):
        dialogue = language == "es" and _SPANISH_QUESTION.match(word) is not None
        attribution = language == "es" and line.endswith("—.")
        sentence = _SENTENCE_END.search(line) is not None and not attribution and not _held_abbreviation(line)
        full = len(line) + len(word) >= CHUNK_CHARS
        if line and (
            full or (sentence and (len(line) >= SENTENCE_BREAK_CHARS or dialogue) and has_speech(word))
        ):
            lines.append(line)
            line = ""
        line += (" " if line else "") + word
    if line:
        lines.append(line)
    return lines


def _spoken_words(paragraph: str) -> list[str]:
    """Return the words, with an unbroken run of characters in bounded pieces."""
    return [
        word[index : index + LONGEST_WORD_CHARS]
        for word in paragraph.split()
        for index in range(0, len(word), LONGEST_WORD_CHARS)
    ]


def _held_abbreviation(line: str) -> bool:
    """Keep a title or an initial such as "J." with the name that follows it."""
    last = _LAST_ABBREVIATION.search(line)
    return last is not None and (
        _TITLE.fullmatch(last[1]) is not None or _INITIAL.fullmatch(last[1]) is not None
    )


def _prompt(language: str, line: str) -> str:
    value = unicodedata.normalize("NFC", line)
    if language == "ru":
        for pattern, replacement in _RUSSIAN_CONTEXT:
            value = pattern.sub(replacement, value)
    else:
        value = _pause_cues(language, value)
    return value if _SPOKEN_END.search(value) else value + "."


def _pause_cues(language: str, value: str) -> str:
    pause = "..." if language == "es" else "…"
    if language == "es":
        value = regex.sub(r"^—", "", value)
        value = regex.sub(r"—\.", ".", value)
        value = regex.sub(r"([?!])\s+—", r"\1 ", value)
        value = regex.sub(r"\.\s+—", ". ", value)
        value = regex.sub(r"\s+—", ", ", value)
        value = value.replace("…", pause)
    # Use a clause break or a sentence boundary. Never put a pause between
    # arbitrary words, in a decimal, or after an initial.
    value = regex.sub(
        r"""(\p{L}{2,})\.(?=[”»"’]*\s+["“«—\p{Lu}])""",
        lambda match: match[0] if _TITLE.fullmatch(match[1]) else match[1] + pause,
        value,
    )
    value = regex.sub(r"^([^,.!?…:;¿¡]{4,24}),\s+", lambda match: match[1] + pause + " ", value)
    value = regex.sub(r"[‘’]", "'", value)
    if language != "en":
        value = regex.sub(r"""["“”«»()\[\]]""", "", value).replace("–", ",")
    if language == "fr":
        value = regex.sub(r"[;:]", ",", value)
    if language == "es":
        value = regex.sub(r"[¡¿]", "", value)
    value = _PLACE[language].sub(r"\1, ", value)
    return regex.sub(r"([.!?…])\s*[,;:]", r"\1", " ".join(value.split()))


class RussianStress:
    """Marks the stressed vowel of a Russian word from the bundled dictionary.

    The dictionary is an acyclic graph of 32-bit edges. The high byte is one
    CP1251 letter or its stressed form, bits 2-23 are the target node, bit 1
    ends the edge list of a node, and bit 0 ends a word.
    """

    _PLAIN = {
        129: 224, 144: 224, 131: 229, 154: 229, 184: 229, 140: 232, 157: 232, 156: 238, 158: 238,
        159: 243, 161: 243, 165: 251, 178: 251, 179: 253, 188: 253, 186: 254, 189: 254, 190: 255, 191: 255,
    }  # fmt: skip
    _STRESSED = frozenset((144, 154, 157, 158, 159, 178, 179, 186, 191))
    _WORD = regex.compile(rf"[А-Яа-яЁё{ACUTE}]+")
    _LONGEST_WORD = 63

    def __init__(self, edges: Sequence[int]) -> None:
        self._edges = edges

    def mark(self, text: str) -> str:
        """Add an acute accent. A word with an accent or `ё` keeps the choice of the author."""
        return self._WORD.sub(lambda match: self._mark_word(match[0]), text)

    def _mark_word(self, word: str) -> str:
        if ACUTE in word or "ё" in word.lower() or len(word) > self._LONGEST_WORD:
            return word
        index = self._stress([224 + (ord(letter) - 1040) % 32 for letter in word], 0, 0, -1)
        return word if index < 0 else word[: index + 1] + ACUTE + word[index + 1 :]

    def _stress(self, letters: list[int], index: int, node: int, stressed: int) -> int:
        while node < len(self._edges):
            edge = int(self._edges[node])
            label = edge >> 24
            if self._PLAIN.get(label, label) == letters[index]:
                position = index if label in self._STRESSED else stressed
                if index + 1 == len(letters):
                    if edge & 1:
                        return position
                elif target := (edge & 0xFFFFFF) >> 2:
                    found = self._stress(letters, index + 1, target, position)
                    if found >= 0:
                        return found
            if edge & 2:
                return -1
            node += 1
        return -1
