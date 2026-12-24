"""Word stress for the Russian Pocket TTS narrator.

The bundled dictionary marks each word that has one possible stress. RuAccent reads
the sentence and selects the stress of homographs and of words that the dictionary
does not contain.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Sequence

import regex

ACUTE = "\u0301"
STRESS_DIRECTORY = "stress"
HOMOGRAPH_MODEL = "turbo3.1"
# The RuAccent dictionary has `севе́ро`, which gives a wrong stress in `северо-запад`.
_CORRECTED_ACCENTS = {"северо": "с+еверо"}

_LETTER = "[А-Яа-яЁё]"
_LETTERS = regex.compile(_LETTER)
_VOWELS = regex.compile("[аеёиоуыэюя]", regex.IGNORECASE)
_STRESSED_LETTER = regex.compile(rf"(\+?)({_LETTER})")
_WORD_PART = regex.compile(rf"[А-Яа-яЁё{ACUTE}]+")
_AUTHOR_STRESS = regex.compile(f"[Ёё{ACUTE}]")
# The stress is never in the prefix `кое-` or in a particle, as in `что-нибудь`.
_STEM = regex.compile(r"(?:кое-)?(?P<stem>.+?)(?:-(?:то|либо|нибудь))?", regex.IGNORECASE)
# The adverb `по-мо́ему` does not have the stress of the pronoun `моему́`.
_POSSESSIVE_ADVERB = regex.compile(r"по-(?:мо|тво|сво)(?=ему\Z)", regex.IGNORECASE)
_WORD = regex.compile(rf"{_WORD_PART.pattern}(?:-{_WORD_PART.pattern})*")


class StressDictionary:
    """The bundled dictionary. It has no answer for a homograph or an unknown word.

    The dictionary is an acyclic graph of 32-bit edges. The high byte is one
    CP1251 letter or its stressed form, bits 2-23 are the target node, bit 1
    ends the edge list of a node, and bit 0 ends a word.
    """

    _PLAIN = {
        129: 224, 144: 224, 131: 229, 154: 229, 184: 229, 140: 232, 157: 232, 156: 238, 158: 238,
        159: 243, 161: 243, 165: 251, 178: 251, 179: 253, 188: 253, 186: 254, 189: 254, 190: 255, 191: 255,
    }  # fmt: skip
    _STRESSED = frozenset((144, 154, 157, 158, 159, 178, 179, 186, 191))
    _LONGEST_WORD = 63

    def __init__(self, edges: Sequence[int]) -> None:
        self._edges = edges

    def stressed_letter(self, word: str) -> int | None:
        """Return the index of the stressed letter."""
        if len(word) > self._LONGEST_WORD:
            return None
        index = self._stress([224 + (ord(letter) - 1040) % 32 for letter in word], 0, 0, -1)
        return None if index < 0 else index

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


class RussianStress:
    """Adds acute accents to a Russian text and changes nothing else in it."""

    def __init__(self, dictionary: StressDictionary, accentuate: Callable[[str], str]) -> None:
        """`accentuate` returns the text with a plus sign before each stressed vowel."""
        self._dictionary = dictionary
        self._accentuate = accentuate

    def mark(self, text: str) -> str:
        """Mark the stress. A word, or a part of a compound, with an accent or `ё` keeps the choice of the author."""
        in_sentence = self._sentence_stress(text)

        def mark_word(match: regex.Match) -> str:
            word = match[0]
            if len(_VOWELS.findall(word)) < 2:
                return word
            start, end = _STEM.fullmatch(word).span("stem")
            open_parts = [part for part in _WORD_PART.finditer(word, start, end) if not _AUTHOR_STRESS.search(part[0])]
            open_letters = [index for part in open_parts for index in range(*part.span())]
            vowels = [vowel.start() for vowel in _VOWELS.finditer(word, start, end)]
            selected = [index for index in open_letters if match.start() + index in in_sentence]
            in_dictionary = [
                part.start() + index
                for part in open_parts
                if (index := self._dictionary.stressed_letter(part[0])) is not None
            ]
            if adverb := _POSSESSIVE_ADVERB.match(word, start, end):
                stressed = [adverb.end() - 1]
            elif len(vowels) == 1:
                stressed = [index for index in vowels if index in open_letters]
            elif "-" in word[start:end]:
                stressed = selected or in_dictionary
            else:
                stressed = in_dictionary or selected
            return "".join(letter + ACUTE * (index in stressed) for index, letter in enumerate(word))

        return _WORD.sub(mark_word, text)

    def _sentence_stress(self, text: str) -> set[int]:
        """Return the index of each letter that has the stress in its sentence.

        RuAccent can replace `е` with `ё`, but it keeps the sequence of letters.
        """
        accentuated = self._accentuate(text.replace(ACUTE, "").replace("…", "..."))
        pairs = zip(_LETTERS.finditer(text), _STRESSED_LETTER.finditer(accentuated), strict=True)
        return {letter.start() for letter, marked in pairs if marked[1]}


def load_ruaccent(directory: Path) -> Callable[[str], str]:
    """Load RuAccent from the files of the catalog. It downloads files only if one of them is missing."""
    from ruaccent import RUAccent

    ruaccent = RUAccent()
    ruaccent.load(HOMOGRAPH_MODEL, custom_dict=_CORRECTED_ACCENTS, workdir=str(directory))
    return ruaccent.process_all
