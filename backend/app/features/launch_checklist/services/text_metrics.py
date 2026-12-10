"""Kengetallen van de hoofdtekst van een pagina: hash, simhash, leesbaarheid en zinnen.

Pure functies (geen I/O). De tekst zelf wordt niet opgeslagen; alleen deze getallen gaan
naar `facts` (zie `inventory.fill_from_html`).
- `text_hash`: md5 van de genormaliseerde tekst, voor exact dubbele inhoud.
- `simhash`: 64-bit simhash over 3-woord-shingles, voor bijna-dubbele inhoud (Hamming-afstand).
- `flesch`: Flesch-Douma, de Nederlandse variant van Flesch Reading Ease.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

MIN_HASH_CHARS = 200
MIN_SIMHASH_WORDS = 50
MIN_FLESCH_WORDS = 100
MIN_SENTENCE_WORDS = 5  # korter en zonder leesteken: een kop, knop of lijstregel, geen zin
SHINGLE_SIZE = 3

_TOKEN_RE = re.compile(r"\w+", re.UNICODE)
# Woorden voor de leesbaarheid: alleen letters (getallen tellen niet), met ' of - ertussen.
_LETTER_WORD_RE = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", re.UNICODE)
# Zinsgrens: leesteken gevolgd door witruimte of het einde, of een regelovergang (de parser
# zet die tussen blokelementen, zodat koppen en lijstitems een eigen zin zijn).
_SENTENCE_SPLIT_RE = re.compile(r"[.!?…]+(?=\s|$)|\n")
# Lettergrepen: klinkergroepen. Een trema begint een nieuwe lettergreep (ideeën = i-dee-ën);
# "ij" telt als één klank (de j is geen klinker).
_SYLLABLE_RE = re.compile(r"[äëïöü]|[aeiouyàáâèéêìíîòóôùúû]+")
# Per bit van een byte: tabel die een byte vertaalt naar 1 (bit staat aan) of 0.
_BIT_TABLES = [bytes((value >> bit) & 1 for value in range(256)) for bit in range(8)]


def normalize(text: str) -> str:
    """Kleine letters, alleen woordtekens, enkele spaties."""
    return " ".join(_TOKEN_RE.findall(text.lower()))


def text_hash(text: str) -> str | None:
    """md5 van de genormaliseerde tekst; None onder MIN_HASH_CHARS tekens."""
    norm = normalize(text)
    if len(norm) < MIN_HASH_CHARS:
        return None
    return hashlib.md5(norm.encode("utf-8")).hexdigest()


def simhash(text: str) -> str | None:
    """64-bit simhash (16 hex-tekens) over 3-woord-shingles; None onder MIN_SIMHASH_WORDS woorden.

    Elke shingle krijgt een 64-bit hash (blake2b); een bit van de uitkomst staat aan als
    die bit in meer dan de helft van de shingles aan staat. De bits worden per byte-kolom
    in C geteld (`bytes.translate` + `count`), zodat lange teksten snel blijven.
    """
    words = normalize(text).split()
    if len(words) < MIN_SIMHASH_WORDS:
        return None
    shingles = [" ".join(words[i:i + SHINGLE_SIZE]) for i in range(len(words) - SHINGLE_SIZE + 1)]
    digests = b"".join(hashlib.blake2b(s.encode("utf-8"), digest_size=8).digest() for s in shingles)
    total = len(shingles)
    fingerprint = 0
    for position in range(8):
        column = digests[position::8]
        for bit in range(8):
            if column.translate(_BIT_TABLES[bit]).count(1) * 2 > total:
                fingerprint |= 1 << ((7 - position) * 8 + bit)
    return f"{fingerprint:016x}"


def hamming(a: str, b: str) -> int:
    """Aantal verschillende bits tussen twee simhashes (hex)."""
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def count_sentences(text: str) -> int:
    """Aantal stukken tussen zinsgrenzen met minstens één woord."""
    return sum(1 for part in _SENTENCE_SPLIT_RE.split(text) if _LETTER_WORD_RE.search(part))


def count_syllables(word: str) -> int:
    """Eenvoudige Nederlandse telling: klinkergroepen, minstens 1."""
    return max(1, len(_SYLLABLE_RE.findall(word.lower())))


_SENTENCE_PARTS_RE = re.compile(r"([.!?…]+(?=\s|$)|\n)")


def prose_sentences(text: str) -> list[list[str]]:
    """De zinnen van de lopende tekst, elk als lijst woorden.

    Koppen, knoppen, namen in een overzicht en losse lijstregels zijn geen lopende tekst: een
    stuk zonder leesteken aan het eind telt alleen mee vanaf MIN_SENTENCE_WORDS woorden. Zonder
    dat krijgt een pagina met vooral een lijst namen een onzinnig lage leesbaarheidsscore.
    """
    parts = _SENTENCE_PARTS_RE.split(text)
    sentences: list[list[str]] = []
    for i in range(0, len(parts), 2):
        words = _LETTER_WORD_RE.findall(parts[i])
        closed = i + 1 < len(parts) and parts[i + 1] != "\n"
        if words and (closed or len(words) >= MIN_SENTENCE_WORDS):
            sentences.append(words)
    return sentences


def flesch_douma(text: str) -> float | None:
    """206,835 − 0,93 × (woorden per zin) − 77 × (lettergrepen per woord), over de lopende tekst.

    None onder MIN_FLESCH_WORDS woorden lopende tekst (zie `prose_sentences`).
    """
    sentences = prose_sentences(text)
    words = [w for sentence in sentences for w in sentence]
    if len(words) < MIN_FLESCH_WORDS:
        return None
    syllables = sum(count_syllables(w) for w in words)
    score = 206.835 - 0.93 * (len(words) / len(sentences)) - 77 * (syllables / len(words))
    return round(score, 1)


def text_facts(text: str) -> dict[str, Any]:
    """De sleutels voor `facts`: text_hash, simhash, flesch, sentences (zinnen lopende tekst)."""
    return {
        "text_hash": text_hash(text),
        "simhash": simhash(text),
        "flesch": flesch_douma(text),
        "sentences": len(prose_sentences(text)),
    }
