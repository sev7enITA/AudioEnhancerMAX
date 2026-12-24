"""User-selected recognition hints and non-destructive transcript corrections."""

import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

Phrase = Annotated[str, Field(min_length=1, max_length=120, pattern=r"^[^\r\n\x00]+$")]
Replacement = Annotated[str, Field(max_length=120, pattern=r"^[^\r\n\x00]*$")]


class Vocabulary(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    hints: list[Phrase] = Field(default_factory=list, max_length=32)
    replacements: dict[Phrase, Replacement] = Field(default_factory=dict, max_length=32)

    @model_validator(mode="after")
    def limits(self):
        keys = [key.casefold() for key in self.replacements]
        if len(set(keys)) != len(keys):
            raise ValueError("Use only one correction per source phrase.")
        if sum(map(len, self.hints)) + sum(len(k) + len(v) for k, v in self.replacements.items()) > 3000:
            raise ValueError("Limit recognition vocabulary to 3,000 characters.")
        return self

    @property
    def prompt(self) -> str | None:
        return ", ".join(dict.fromkeys(self.hints)) or None

    def correct(self, segment: dict) -> dict:
        if not self.replacements:
            return segment
        rules = {key.casefold(): value for key, value in self.replacements.items()}
        alternatives = "|".join(re.escape(key) for key in sorted(rules, key=len, reverse=True))
        pattern = re.compile(r"(?<!\w)(?:" + alternatives + r")(?!\w)", re.IGNORECASE)
        raw = segment["text"]
        text = pattern.sub(lambda match: rules.get(match[0].casefold(), match[0]), raw).strip()
        if text == raw:
            return segment
        result = {**segment, "text": text, "asr_text": raw}
        if "words" in result:
            result["asr_words"] = result.pop("words")
        return result
