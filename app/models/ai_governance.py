"""Private, local provenance and review contracts."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
ReviewDecision = Literal["approved", "rejected"]


class VoiceLicenseDeclaration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reference: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    scope: Literal["local-review", "project-use", "distribution"]


class RenderGovernance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str = Field(max_length=100)
    origin_render_id: str = Field(pattern=r"^[a-f0-9]{8}-[a-f0-9]{3}$")
    turn: int = Field(ge=1, le=24)
    start_frame: int = Field(ge=0)
    end_frame: int = Field(gt=0)
    voice_license: VoiceLicenseDeclaration | None = None
    binding_sha256: Digest


class HumanDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: ReviewDecision
    binding_sha256: Digest
    expected_event_sha256: Digest | None = None


class DecisionEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: ReviewDecision
    binding_sha256: Digest
    preceding_sha256: Digest | None = None
    event_sha256: Digest
    recorded_at: str = Field(max_length=40)
    actor: Literal["local-operator"] = "local-operator"
