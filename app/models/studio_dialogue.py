"""Contracts for Studio dialogue, including portable take evidence."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models.schemas import DialogueTurn


Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
RenderId = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{8}-[a-f0-9]{3}$")]


class TurnDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    turn: DialogueTurn
    pronunciation: str = Field(default="", max_length=4000)


class DialogueImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)
    render_id: RenderId
    turns: list[DialogueTurn] = Field(min_length=1, max_length=24)
    pronunciation: str = Field(default="", max_length=4000)


class PreviewTurn(TurnDraft):
    revision: int = Field(ge=1)


class ApplyTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)
    render_id: RenderId


class VoiceEvidence(BaseModel):
    voice_id: str = Field(max_length=100)
    voice_name: str | None = Field(default=None, max_length=160)
    voice_profile_id: str | None = Field(default=None, max_length=100)
    engine: str = Field(max_length=100)
    engine_version: str | None = Field(default=None, max_length=100)
    model: str | None = Field(default=None, max_length=200)
    execution: str = Field(max_length=100)
    language: str = Field(max_length=32)


class TakeEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    render_id: RenderId
    render_version: str = Field(max_length=40)
    render_build: str = Field(max_length=40)
    rendered_at: str = Field(max_length=40)
    voice: VoiceEvidence
    directions: list[Annotated[str, StringConstraints(max_length=24)]] = Field(max_length=12)
    input_sha256: Digest
    pcm_sha256: Digest
    render_sha256: Digest
    previous_source_sha256: Digest | None = None
    origin: Literal["local_render", "project_package"] = "local_render"


class DialogueSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft: TurnDraft
    take: TakeEvidence


class DialogueReview(BaseModel):
    revision: int = Field(ge=1)
    reviewed_at: str = Field(max_length=40)
    source_sha256: Digest
