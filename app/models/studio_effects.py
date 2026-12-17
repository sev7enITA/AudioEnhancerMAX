"""Requests and portable provenance for generated Studio effects."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models.studio_dialogue import Digest, SceneContext


Recipe = Literal["rain", "wind", "footsteps", "knock", "creak", "thunder"]
Seconds = Annotated[float, Field(ge=0, le=7200, allow_inf_nan=False)]


class EffectRecipe(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sound: Recipe
    duration: float = Field(ge=0.5, le=30, allow_inf_nan=False)
    intensity: int = Field(default=55, ge=0, le=100)


class EffectPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)
    start: Seconds
    recipe: EffectRecipe
    seed: int | None = Field(default=None, ge=0, le=2**32 - 1)


class EffectApply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)
    preview_id: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]


class EffectEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    engine: Literal["studio-procedural-sfx-v1"] = "studio-procedural-sfx-v1"
    recipe: EffectRecipe
    seed: int = Field(ge=0, le=2**32 - 1)
    sample_rate: Literal[48000] = 48000
    frames: int = Field(ge=24000, le=1440000)
    numpy_version: str = Field(max_length=32)
    scipy_version: str = Field(max_length=32)
    recipe_sha256: Digest
    pcm_sha256: Digest
    preview_sha256: Digest
    app_version: str = Field(max_length=40)
    app_build: str = Field(max_length=40)
    generated_at: str = Field(max_length=40)
    project_id: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
    project_revision: int = Field(ge=1)
    scene: SceneContext
    start: Seconds
    origin: Literal["local_render", "project_package"] = "local_render"
