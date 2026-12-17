"""Parse local IPA entries and retain exact attributed spans for Dialogue."""
from collections import Counter
import hashlib
import re
from typing import TypedDict
import unicodedata


_SCOPE = re.compile(r"(?:it|en)(?:-[a-z]{2})?", re.IGNORECASE)
_SYMBOLS = re.compile(r"[a-zæçðøœŋħɸβθχʕˈˌːˑ‿. \u0250-\u02AF\u0300-\u036F]+")
_STRESS = frozenset("ˈˌːˑ.‿ ")


class IPASpan(TypedDict):
    start: int
    length: int
    ipa: str
    locale: str
    term_sha256: str


class AttributedSpeech(TypedDict):
    text: str
    ipa: list[IPASpan]


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def utf16_units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def parse(source: str) -> dict[str, dict[str, str]]:
    scopes: dict[str, dict[str, str]] = {}
    for number, line in enumerate(source.splitlines(), 1):
        if not line.strip():
            continue
        label, sep, notation = (part.strip() for part in line.partition("="))
        scope, bar, term = (part.strip() for part in label.partition("|"))
        if bar:
            if not _SCOPE.fullmatch(scope):
                raise ValueError(f"IPA dictionary line {number} needs an Italian or English language code.")
            scope = scope.lower()
        else:
            term, scope = label, ""
        delimiters = (notation[:1], notation[-1:])
        if (not sep or not term or len(term) > 100 or any(symbol in term for symbol in "[]|")
                or delimiters not in (("/", "/"), ("[", "]"))):
            raise ValueError(f"IPA dictionary line {number} requires Word = /pronunciation/.")
        ipa = unicodedata.normalize("NFC", notation[1:-1].strip())
        # Keep decomposed combinations (for example nasalization) when checking the alphabet.
        phonemes = unicodedata.normalize("NFD", ipa)
        if (len(phonemes) > 100 or not _SYMBOLS.fullmatch(phonemes)
                or not any(char not in _STRESS and unicodedata.category(char).startswith("L") for char in phonemes)):
            raise ValueError(f"IPA dictionary line {number} contains invalid phonetic notation.")
        rules = scopes.setdefault(scope, {})
        if term in rules:
            raise ValueError(f"IPA dictionary line {number} repeats a term for the same language.")
        rules[term] = ipa
    return scopes


def for_language(scopes: dict[str, dict[str, str]], language: str) -> dict[str, tuple[str, str]]:
    locale = language.lower().replace("_", "-")
    result = {}
    for scope in dict.fromkeys(("", locale.split("-")[0], locale)):
        result.update({term: (ipa, scope) for term, ipa in scopes.get(scope, {}).items()})
    return result


def term_pattern(terms) -> re.Pattern | None:
    alternatives = "|".join(re.escape(term) for term in sorted(terms, key=len, reverse=True))
    return re.compile(rf"(?<!\w)(?:{alternatives})(?!\w)") if alternatives else None


def attribute(passage: str, pattern: re.Pattern | None, aliases: dict[str, str],
              phonetic: dict[str, tuple[str, str]]) -> str | AttributedSpeech:
    if not phonetic:
        return pattern.sub(lambda match: aliases[match.group()], passage) if pattern else passage

    combined = term_pattern(dict.fromkeys((*phonetic, *aliases)))
    chunks: list[str] = []
    spans: list[IPASpan] = []
    offset = 0
    position = 0
    for match in combined.finditer(passage):
        term = match.group()
        unchanged = passage[position:match.start()]
        chunks.append(unchanged)
        offset += utf16_units(unchanged)
        if term in phonetic:
            ipa, locale = phonetic[term]
            spans.append({"start":offset, "length":utf16_units(term), "ipa":ipa,
                          "locale":locale, "term_sha256":digest(term)})
            replacement = term
        else:
            replacement = aliases[term]
        chunks.append(replacement)
        offset += utf16_units(replacement)
        position = match.end()
    chunks.append(passage[position:])
    spoken = "".join(chunks)
    return {"text":spoken, "ipa":spans} if spans else spoken


def evidence(steps) -> dict | None:
    applied = Counter((span["locale"], span["term_sha256"], digest(span["ipa"]))
                      for _, part in steps if isinstance(part, dict) for span in part["ipa"])
    if not applied:
        return None
    return {
        "method": "avfaudio-ipa-v1",
        "matches": sum(applied.values()),
        "rules": [
            {"locale":locale, "term_sha256":term, "ipa_sha256":ipa, "matches":count}
            for (locale, term, ipa), count in sorted(applied.items())
        ],
    }
