"""Contracts for Studio dialogue, including portable take evidence."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models.ai_governance import DecisionEvidence, RenderGovernance, ReviewDecision
from app.models.schemas import DialogueTurn


Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
RenderId = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{8}-[a-f0-9]{3}$")]
ClipId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


class TurnDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    turn: DialogueTurn
    pronunciation: str = Field(default="", max_length=4000)
    pronunciation_ipa: str = Field(default="", max_length=4000)


class DialogueImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)
    render_id: RenderId
    turns: list[DialogueTurn] = Field(min_length=1, max_length=24)
    pronunciation: str = Field(default="", max_length=4000)
    pronunciation_ipa: str = Field(default="", max_length=4000)


class ContinuityChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reference_clip_id: ClipId
    follow_scene: bool = True


class PreviewTurn(TurnDraft):
    revision: int = Field(ge=1)
    continuity: ContinuityChoice | None = None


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
    model_revision: str | None = Field(default=None, max_length=100)
    execution: str = Field(max_length=100)
    language: str = Field(max_length=32)


class SceneContext(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(max_length=80)
    start: float = Field(ge=0, le=7200, allow_inf_nan=False)


class ContinuityReference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    clip_id: ClipId
    source_sha256: Digest
    pcm_sha256: Digest
    spoken_sha256: Digest
    scene: SceneContext
    reviewed_revision: int | None = Field(default=None, ge=1)


class ContinuityEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    method: Literal["qwen3-icl-v1"]
    project_revision: int = Field(ge=1)
    reference: ContinuityReference
    prior_turn: ContinuityReference | None = None
    scene: SceneContext
    follow_scene: bool
    style: Literal["neutral", "calm", "energetic", "expressive"]
    seed: int = Field(ge=0, le=2**31 - 1)
    conditioning_pcm_sha256: Digest
    conditioning_text_sha256: Digest


class IPARuleEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    locale: str = Field(pattern=r"^(?:(?:it|en)(?:-[a-z]{2})?)?$")
    term_sha256: Digest
    ipa_sha256: Digest
    matches: int = Field(ge=1)


class IPAEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    method: Literal["avfaudio-ipa-v1"]
    matches: int = Field(ge=1)
    rules: list[IPARuleEvidence] = Field(min_length=1, max_length=1000)


class DubbingEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    method: Literal["natural-rate-pad-v1", "bounded-tempo-pad-v1"] = "natural-rate-pad-v1"
    comparison_id: ClipId
    project_revision: int = Field(ge=1)
    scene: SceneContext
    source_clip_id: ClipId
    source_sha256: Digest
    source_input_sha256: Digest
    source_language: str = Field(max_length=32)
    target_language: str = Field(max_length=32)
    script_origin: Literal["editor_supplied", "local_translation", "edited_local_translation"]
    suggested_text_sha256: Digest | None = None
    translation_engine: Literal["apple-translation-installed"] | None = None
    translation_engine_version: str | None = Field(default=None, max_length=32)
    start_frame: int = Field(ge=0)
    end_frame: int = Field(gt=0)
    source_offset_frames: int = Field(ge=0)
    padding_frames: int = Field(ge=0)
    spoken_frames: int = Field(gt=0)
    spoken_pcm_sha256: Digest
    fitted_pcm_sha256: Digest | None = None
    tempo_factor: float | None = Field(default=None, gt=1, le=1.15)


class CaptionTakeOrigin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cue_id: ClipId
    source_clip_ids: list[ClipId] = Field(max_length=256)
    source_sha256: Digest | None
    cue_sha256: Digest
    project_revision: int = Field(ge=1)
    start_frame: int = Field(ge=0)
    end_frame: int = Field(gt=0)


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
    continuity: ContinuityEvidence | None = None
    pronunciation: IPAEvidence | None = None
    dubbing: DubbingEvidence | None = None
    caption_origin: CaptionTakeOrigin | None = None
    governance: RenderGovernance | None = None
    dialogue_decision: DecisionEvidence | None = None


class DialogueSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft: TurnDraft
    take: TakeEvidence


class DialogueReview(BaseModel):
    revision: int = Field(ge=1)
    reviewed_at: str = Field(max_length=40)
    source_sha256: Digest
    decision: ReviewDecision = "approved"
    binding_sha256: Digest | None = None
    actor: Literal["local-operator"] = "local-operator"
