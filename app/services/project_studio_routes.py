"""Same-origin Studio requests and bounded background work."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import logging
import mimetypes
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from typing import Literal
from uuid import uuid4
from starlette.background import BackgroundTask

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import Field

from app.config import UPLOAD_DIR
from app.models.ai_governance import ReviewDecision
from app.models.studio_dialogue import ApplyTurn, DialogueImport, PreviewTurn
from app.models.studio_effects import EffectApply, EffectPreview
from app.release import APP_VERSION
from app.services import project_studio as studio
from app.services import studio_approvals, studio_captions, studio_comparison, studio_signer_trust
from app.services import studio_redaction, studio_delivery_policy, studio_credentials, content_credentials, studio_fcpxml
from app.services import studio_caption_dubbing, studio_speakers, studio_stems, studio_video_delivery, studio_voice_conversion
from app.services import studio_audioseal, studio_handoff, studio_listening_package, studio_selection, studio_similarity, studio_timeline_values
from app.services import audio_preview, dialogue, studio_dialogue, studio_dubbing, studio_effects
from app.services.artifact_store import atomic_json
from app.services.tts import LocalSpeechUnavailable

LOG = logging.getLogger(__name__)
router = APIRouter(prefix="/api/studio")
executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="studio")
jobs: dict[str, dict] = {}
jobs_lock = threading.Lock()
similarity_slot = threading.BoundedSemaphore(1)
selection_measurement_slot = threading.BoundedSemaphore(1)
speaker_analysis_slot = threading.BoundedSemaphore(1)
handoff_slot = threading.BoundedSemaphore(1)
listening_review_slot = threading.BoundedSemaphore(1)


def require_local(request: Request):
    from app.main import _require_local_credentials_request
    _require_local_credentials_request(request, "Studio projects")


def operation(call, *args, **kwargs):
    try:
        return call(*args, **kwargs)
    except (studio.StaleStudioProject, studio_signer_trust.SignerConflict) as error:
        raise HTTPException(409, str(error)) from error
    except studio_timeline_values.RecoveryBaseUnavailable as error:
        raise HTTPException(410, str(error)) from error
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except LocalSpeechUnavailable as error:
        raise HTTPException(503, str(error)) from error
    except OSError as error:
        LOG.exception("Studio storage operation failed")
        raise HTTPException(503, "Studio storage is unavailable. Check the available disk space.") from error


class ProjectCreate(studio.StudioModel):
    name: str = Field(min_length=1, max_length=80)


class ProjectSave(studio.StudioModel):
    revision: int = Field(ge=1)
    label: str = Field(min_length=1, max_length=100)
    document: studio.StudioDocument


class ResumePosition(studio.StudioModel):
    revision: int = Field(ge=1)
    time: studio.SECONDS
    opened: bool = False


class RestoreRequest(studio.StudioModel):
    revision: int = Field(ge=1)
    target: int = Field(ge=1)


class NavigateRequest(studio.StudioModel):
    revision: int = Field(ge=1)
    direction: Literal["undo", "redo"]


class ReviewClipRequest(studio.StudioModel):
    revision: int = Field(ge=1)


class DialogueClipDecision(ReviewClipRequest):
    decision: ReviewDecision = "approved"


class TrustedSignerCreate(studio.StudioModel):
    name: str = Field(min_length=1, max_length=80)
    fingerprint: str = Field(min_length=64, max_length=64)


class TrustedSignerReplace(studio.StudioModel):
    previous_fingerprint: str = Field(min_length=64, max_length=64)
    fingerprint: str = Field(min_length=64, max_length=64)


class ApproveRevision(studio.StudioModel):
    revision: int = Field(ge=1)
    format: studio_captions.SubtitleFormat
    parents: list[studio_approvals.Digest] = Field(max_length=studio_approvals.MAX_APPROVALS)
    official: bool = False


class WorkspaceSource(studio.StudioModel):
    file_id: studio.IDENTITY
    name: str = Field(min_length=1, max_length=160)


class StudioJob(studio.StudioModel):
    revision: int = Field(ge=1)
    kind: Literal["preview", "render", "consolidate", "transcribe", "silences", "subtitles", "captions", "isolate", "split-stems", "voice-conversion",
                  "effect-comparison", "dubbing-comparison", "revision-comparison", "redacted-delivery",
                  "signed-studio-wav", "fcpxml-delivery", "audioseal-delivery", "reviewer-delivery", "video-delivery"]
    format: Literal["wav", "flac"] = "wav"
    asset_id: studio.IDENTITY | None = None
    scene_start: studio.SECONDS = 0
    dubbing: studio_dubbing.DubbingDraft | None = None
    comparison: studio_comparison.Comparison | None = None
    redaction: studio_redaction.Redaction | None = None
    delivery_policy: studio_delivery_policy.ArchivePolicy | None = None
    render_job_id: studio.IDENTITY | None = None
    reviewer_delivery: studio_handoff.ReviewerDelivery | None = None
    video_delivery: studio_video_delivery.VideoDelivery | None = None
    voice_conversion: studio_voice_conversion.Conversion | None = None


class SourceComparison(studio.StudioModel):
    revision: int = Field(ge=1)
    reference_id: studio.IDENTITY
    candidate_id: studio.IDENTITY


@router.post("/projects/{project_id}/source-similarity")
def source_similarity(request: Request, project_id: studio.IDENTITY, body: SourceComparison):
    require_local(request)
    if not similarity_slot.acquire(blocking=False):
        raise HTTPException(429, "Wait for the current source comparison to finish.")
    try:
        project = operation(studio_dialogue.current_project, project_id, body.revision)
        evidence = operation(studio_similarity.compare, project, body.reference_id, body.candidate_id)
    finally:
        similarity_slot.release()
    return JSONResponse(evidence, headers={"Cache-Control": "no-store"})


@router.post("/projects/{project_id}/selection-measurements")
def selection_measurements(request: Request, project_id: studio.IDENTITY, body: studio_selection.SelectionMeasurements):
    require_local(request)
    if not selection_measurement_slot.acquire(blocking=False):
        raise HTTPException(429, "Wait for the current Studio measurement to finish.")
    try:
        project = operation(studio_dialogue.current_project, project_id, body.revision)
        evidence = operation(studio_selection.measure, project, body)
    finally:
        selection_measurement_slot.release()
    return JSONResponse(evidence, headers={"Cache-Control": "no-store"})


@router.post("/projects/{project_id}/speaker-analysis")
def speaker_analysis(request: Request, project_id: studio.IDENTITY, body: studio_speakers.SpeakerAnalysis):
    require_local(request)
    if not speaker_analysis_slot.acquire(blocking=False):
        raise HTTPException(429, "Wait for the current speaker analysis to finish.")
    try:
        project = operation(studio_dialogue.current_project, project_id, body.revision)
        evidence = operation(studio_speakers.analyze, project, body)
    finally:
        speaker_analysis_slot.release()
    return JSONResponse(evidence, headers={"Cache-Control": "no-store"})


@router.post("/projects/{project_id}/speaker-analysis/{analysis_id}/caption-labels")
def label_captions(request: Request, project_id: studio.IDENTITY, analysis_id: studio.IDENTITY, body: ReviewClipRequest):
    require_local(request)
    return operation(studio_speakers.label_source_captions, project_id, analysis_id, body.revision)


@router.get("/projects/{project_id}/speaker-analysis/{analysis_id}/{token}.wav")
def speaker_analysis_audio(request: Request, project_id: studio.IDENTITY, analysis_id: studio.IDENTITY,
                           token: studio.IDENTITY):
    require_local(request)
    path = operation(studio_speakers.preview_path, project_id, analysis_id, token)
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "no-store"})


class SpeakerTranscriptRequest(studio.StudioModel):
    revision: int = Field(ge=1)


@router.post("/projects/{project_id}/speaker-analysis/{analysis_id}/{token}/transcript")
def speaker_analysis_transcript(request: Request, project_id: studio.IDENTITY, analysis_id: studio.IDENTITY,
                                token: studio.IDENTITY, body: SpeakerTranscriptRequest):
    require_local(request)
    if not speaker_analysis_slot.acquire(blocking=False):
        raise HTTPException(429, "Wait for the current speaker operation to finish.")
    try:
        evidence = operation(studio_speakers.transcribe_voice, project_id, analysis_id, token, body.revision)
    finally:
        speaker_analysis_slot.release()
    return JSONResponse(evidence, headers={"Cache-Control": "no-store"})


@router.post("/projects/{project_id}/speaker-analysis/{analysis_id}/{token}/decision")
def speaker_analysis_decision(request: Request, project_id: studio.IDENTITY, analysis_id: studio.IDENTITY,
                              token: studio.IDENTITY, body: studio_speakers.SpeakerDecision):
    require_local(request)
    if not speaker_analysis_slot.acquire(blocking=False):
        raise HTTPException(429, "Wait for the current speaker operation to finish.")
    try:
        decision = operation(studio_speakers.decide, project_id, analysis_id, token, body)
    finally:
        speaker_analysis_slot.release()
    return JSONResponse(decision, headers={"Cache-Control": "no-store"})


@router.get("/speaker-profiles")
def speaker_profiles(request: Request):
    require_local(request)
    return JSONResponse(operation(studio_speakers.list_profiles), headers={"Cache-Control": "no-store"})


@router.delete("/speaker-profiles/{profile_id}")
def delete_speaker_profile(request: Request, profile_id: studio.IDENTITY):
    require_local(request)
    operation(studio_speakers.remove_profile, profile_id)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


class DeliveryPreflight(studio.StudioModel):
    revision: int = Field(ge=1)
    format: Literal["wav", "flac"]
    delivery_policy: studio_delivery_policy.ArchivePolicy


@router.post("/projects/{project_id}/fcpxml-return")
def return_fcpxml(request: Request, project_id: studio.IDENTITY, revision: int = Form(..., ge=1),
                  exchange_report: UploadFile = File(...), timeline: UploadFile = File(...),
                  preview_sha256: str | None = Form(None, pattern=r"^[a-f0-9]{64}$")):
    require_local(request)
    limit = studio_fcpxml.MAX_RETURN_BYTES
    if any(item.size is None or not 0 < item.size <= limit for item in (exchange_report, timeline)):
        raise HTTPException(413, "Choose an exchange report and returned FCPXML up to 2 MiB each.")
    project = operation(studio_dialogue.current_project, project_id, revision)
    evidence, document = operation(studio_fcpxml.inspect_return, project, exchange_report.file.read(limit + 1),
                                   timeline.file.read(limit + 1))
    response = evidence
    if preview_sha256 is not None:
        if evidence["review_sha256"] != preview_sha256:
            raise HTTPException(409, "The returned files changed. Compare their timing again.")
        if not evidence["changes"]:
            raise HTTPException(422, "There are no reviewed timing changes to apply.")
        label = f"Apply FCPXML timing · {evidence['returned_xml_sha256'][:12]}"
        operation(studio.save_project, project_id, revision, document, label)
        saved = operation(studio.get_project, project_id, revision + 1)
        evidence.update(applied=True, output_revision=saved["revision"],
                        output_document_sha256=studio_fcpxml.document_digest(saved),
                        review_status="applied-by-local-operator")
        response = {**saved, "fcpxml_evidence": evidence}
    return JSONResponse(response, headers={"Cache-Control": "no-store"})


@router.get("/projects/{project_id}/timeline-values")
def export_timeline_values(request: Request, project_id: studio.IDENTITY, revision: int = Query(..., ge=1),
                           format: studio_timeline_values.Format = Query(...)):
    require_local(request)
    project = operation(studio_dialogue.current_project, project_id, revision)
    payload = operation(studio_timeline_values.export_values, project, format)
    return Response(payload, media_type="text/csv" if format == "csv" else "application/json",
                    headers={"Cache-Control": "no-store",
                             "Content-Disposition": f'attachment; filename="Studio-timeline-r{revision}.{format}"'})


@router.post("/projects/{project_id}/timeline-values")
def import_timeline_values(request: Request, project_id: studio.IDENTITY, revision: int = Form(..., ge=1),
                           format: studio_timeline_values.Format = Form(...), file: UploadFile = File(...),
                           preview_sha256: str | None = Form(None, pattern=r"^[a-f0-9]{64}$"),
                           csv_region: studio_timeline_values.CSVRegion = Form("en-US"),
                           date_order: studio_timeline_values.DateOrder | None = Form(None)):
    require_local(request)
    limit = studio_timeline_values.MAX_BYTES
    if file.size is None or not 0 < file.size <= limit:
        raise HTTPException(413, f"Choose a timeline values file up to {studio_timeline_values.MAX_MIB} MiB.")
    project = operation(studio_dialogue.current_project, project_id, revision)
    evidence, document = operation(studio_timeline_values.preview, project, format, file.file.read(limit + 1),
                                   csv_region, date_order)
    response = evidence
    if preview_sha256 is not None:
        if preview_sha256 != evidence["review_sha256"]:
            raise HTTPException(409, "The preview or imported file changed. Review the values again.")
        if not evidence["changes"]:
            raise HTTPException(422, "There are no reviewed timeline changes to apply.")
        source = studio_timeline_values.audit_source(evidence)
        operation(studio.save_project, project_id, revision, document, f"Imported {format.upper()} timeline values",
                  timeline_value_source=source)
        saved = operation(studio.get_project, project_id, revision + 1)
        evidence.update(applied=True, output_revision=revision + 1)
        response = {**saved, "timeline_values_evidence": evidence}
    return JSONResponse(response, headers={"Cache-Control": "no-store"})


@router.post("/projects/{project_id}/timeline-values-recovery")
def recover_timeline_values(request: Request, project_id: studio.IDENTITY, revision: int = Form(..., ge=1),
                            format: studio_timeline_values.Format = Form(...), file: UploadFile = File(...),
                            resolutions: str | None = Form(None),
                            preview_sha256: str | None = Form(None, pattern=r"^[a-f0-9]{64}$"),
                           csv_region: studio_timeline_values.CSVRegion = Form("en-US"),
                           date_order: studio_timeline_values.DateOrder | None = Form(None)):
    require_local(request)
    limit = studio_timeline_values.MAX_BYTES
    if file.size is None or not 0 < file.size <= limit:
        raise HTTPException(413, f"Choose a timeline values file up to {studio_timeline_values.MAX_MIB} MiB.")
    project = operation(studio_dialogue.current_project, project_id, revision)
    evidence, document = operation(studio_timeline_values.recovery_review, project, format, file.file.read(limit + 1),
                                   resolutions, csv_region, date_order)
    response = evidence
    if preview_sha256 is not None:
        if preview_sha256 != evidence["review_sha256"]:
            raise HTTPException(409, "The file, recovery choices or saved revision changed. Preview the recovery again.")
        if not evidence["ready"]:
            raise HTTPException(422, evidence["validation_error"] or "Resolve all conflicts and keep at least one change.")
        source = studio_timeline_values.audit_source(evidence)
        source["original_base_revision"] = evidence["base_revision"]
        source["decisions"] = [
            {key: item[key] for key in ("entity", "id", "field", "choice", "reason")}
            for item in (*evidence["conflicts"], *evidence["proposals"])
        ]
        operation(studio.save_project, project_id, revision, document, "Recovered outdated timeline values",
                  timeline_value_source=source)
        saved = operation(studio.get_project, project_id, revision + 1)
        evidence.update(applied=True, output_revision=revision + 1)
        response = {**saved, "timeline_values_evidence": evidence}
    return JSONResponse(response, headers={"Cache-Control": "no-store"})


@router.get("/projects/{project_id}/timeline-values-audit")
def timeline_values_audit(request: Request, project_id: studio.IDENTITY, revision: int | None = Query(None, ge=1),
                          before_revision: int | None = Query(None, ge=1)):
    require_local(request)
    return JSONResponse(operation(studio_timeline_values.read_audit, project_id, revision, before_revision),
                        headers={"Cache-Control": "no-store"})


@router.get("/projects/{project_id}/reviewer-preflight")
def reviewer_preflight(request: Request, project_id: studio.IDENTITY, revision: int = Query(..., ge=1)):
    require_local(request)
    if not handoff_slot.acquire(blocking=False):
        raise HTTPException(429, "Wait for the current reviewer package check.")
    try:
        project = operation(studio_dialogue.current_project, project_id, revision)
        evidence = operation(studio_handoff.preflight, project)
    finally:
        handoff_slot.release()
    return JSONResponse(evidence, headers={"Cache-Control": "no-store"})


@router.post("/projects/{project_id}/delivery-preflight")
def delivery_preflight(request: Request, project_id: studio.IDENTITY, body: DeliveryPreflight):
    require_local(request)
    project = operation(studio_dialogue.current_project, project_id, body.revision)
    evidence = studio_delivery_policy.archive_preflight(project, body.format)
    return JSONResponse(evidence, headers={"Cache-Control": "no-store"})


@router.get("/projects")
def projects(request: Request):
    require_local(request)
    return JSONResponse({
        "projects": operation(studio.list_projects),
        "resume_project_id": operation(studio.last_resumed_project),
        "isolation_available": studio.isolation_repository() is not None,
    }, headers={"Cache-Control": "no-store"})


@router.post("/projects")
def create(request: Request, body: ProjectCreate):
    require_local(request)
    return operation(studio.create_project, body.name)


@router.post("/projects/from-package")
def reopen(request: Request, file: UploadFile = File(...)):
    require_local(request)
    return operation(studio.reopen_portable, file.file)


@router.get("/projects/{project_id}")
def load(request: Request, project_id: studio.IDENTITY, include_resume: bool = False):
    require_local(request)
    return operation(studio.get_project, project_id, include_resume=include_resume)


@router.get("/projects/{project_id}/resume-preview")
def resume_preview(request: Request, project_id: studio.IDENTITY):
    require_local(request)
    return JSONResponse(operation(studio.resume_preview, project_id), headers={"Cache-Control": "no-store"})


@router.put("/projects/{project_id}/resume-position")
def resume_position(request: Request, project_id: studio.IDENTITY, body: ResumePosition):
    require_local(request)
    return operation(studio.save_resume_position, project_id, body.revision, body.time, body.opened)


@router.get("/projects/{project_id}/availability")
def availability(request: Request, project_id: studio.IDENTITY):
    require_local(request)
    project = operation(studio.get_project, project_id)
    return {item["id"]: item["available"] for item in project["assets"]}


@router.put("/projects/{project_id}")
def save(request: Request, project_id: studio.IDENTITY, body: ProjectSave):
    require_local(request)
    return operation(studio.save_project, project_id, body.revision, body.document, body.label)


@router.post("/projects/{project_id}/restore")
def restore(request: Request, project_id: studio.IDENTITY, body: RestoreRequest):
    require_local(request)
    return operation(studio.restore_project, project_id, body.revision, body.target)


@router.post("/projects/{project_id}/navigate")
def navigate(request: Request, project_id: studio.IDENTITY, body: NavigateRequest):
    require_local(request)
    return operation(studio.navigate_project, project_id, body.revision, body.direction)


@router.post("/projects/{project_id}/assets")
def upload(request: Request, project_id: studio.IDENTITY, file: UploadFile = File(...)):
    require_local(request)
    return operation(studio.import_asset, project_id, file.filename, file.file)


@router.post("/projects/{project_id}/dialogue")
def add_dialogue(request: Request, project_id: studio.IDENTITY, body: DialogueImport):
    require_local(request)
    return operation(studio_dialogue.add_dialogue, project_id, body)


@router.post("/projects/{project_id}/dialogue/{clip_id}/preview")
def preview_dialogue(request: Request, project_id: studio.IDENTITY, clip_id: studio.IDENTITY, body: PreviewTurn):
    require_local(request)
    from app.main import APP_BUILD as running_build

    return operation(studio_dialogue.preview_turn, project_id, clip_id, body, APP_VERSION, running_build)


@router.post("/projects/{project_id}/dialogue/{clip_id}/preview/stream")
def stream_dialogue_take(request: Request, project_id: studio.IDENTITY, clip_id: studio.IDENTITY, body: PreviewTurn):
    require_local(request)
    from app.main import APP_BUILD as running_build

    return audio_preview.stream(
        lambda preview: studio_dialogue.preview_turn(project_id, clip_id, body, APP_VERSION, running_build, stream=preview),
        rate=dialogue.RATE, channels=1, scope="studio-dialogue-take", version=APP_VERSION, build=running_build,
        target={"project_id": project_id, "revision": body.revision, "clip_id": clip_id,
                "delivery": "conditioned-turn" if body.continuity else "synthesis-passage"},
    )


@router.post("/projects/{project_id}/preview/stream")
def stream_mix(request: Request, project_id: studio.IDENTITY, body: ReviewClipRequest):
    require_local(request)
    from app.main import APP_BUILD as running_build

    return audio_preview.stream(
        lambda preview: studio.preview_mix(studio_dialogue.current_project(project_id, body.revision), preview),
        rate=studio.RATE, channels=2, scope="studio-mix", version=APP_VERSION, build=running_build,
        target={"project_id": project_id, "revision": body.revision, "start_frame": 0, "delivery": "mix-block"},
    )


@router.post("/projects/{project_id}/dialogue/{clip_id}/apply")
def apply_dialogue(request: Request, project_id: studio.IDENTITY, clip_id: studio.IDENTITY, body: ApplyTurn):
    require_local(request)
    return operation(studio_dialogue.apply_turn, project_id, clip_id, body)


@router.post("/projects/{project_id}/dialogue/{clip_id}/review")
def review_dialogue(request: Request, project_id: studio.IDENTITY, clip_id: studio.IDENTITY, body: DialogueClipDecision):
    require_local(request)
    return operation(studio_dialogue.review_turn, project_id, clip_id, body.revision, body.decision)


@router.get("/projects/{project_id}/ai-governance")
def ai_governance_report(request: Request, project_id: studio.IDENTITY, revision: int | None = None):
    require_local(request)
    project = operation(studio.get_project, project_id, revision)
    return JSONResponse(operation(studio_dialogue.governance_report, project), headers={
        "Cache-Control": "no-store",
        "Content-Disposition": f'attachment; filename="Studio-r{project["revision"]}-ai-governance.json"',
    })


@router.get("/projects/{project_id}/dubbing")
def dubbing_scene(request: Request, project_id: studio.IDENTITY, revision: int, scene_start: studio.SECONDS = 0,
                  source_mode: Literal["dialogue", "captions"] = "dialogue"):
    require_local(request)
    source = studio_caption_dubbing.plan if source_mode == "captions" else studio_dubbing.scene_plan
    return operation(source, project_id, revision, scene_start)


@router.post("/projects/{project_id}/dubbing/translate")
def translate_dubbing(request: Request, project_id: studio.IDENTITY, body: studio_dubbing.TranslateScene):
    require_local(request)
    service = studio_caption_dubbing.translated if body.source_mode == "captions" else studio_dubbing.suggest
    return operation(service, project_id, body)


@router.post("/projects/{project_id}/dubbing/import-srt")
def paired_dubbing_srt(request: Request, project_id: studio.IDENTITY, revision: int = Form(..., ge=1),
                       scene_start: float = Form(0, ge=0, le=7200), file: UploadFile = File(...)):
    require_local(request)
    content = file.file.read(studio_captions.MAX_CAPTION_BYTES + 1)
    if len(content) > studio_captions.MAX_CAPTION_BYTES:
        raise HTTPException(422, "Choose an SRT file up to 4 MB.")
    return operation(studio_caption_dubbing.paired_srt, project_id, revision, scene_start, content)


@router.post("/projects/{project_id}/dubbing/apply")
def apply_dubbing(request: Request, project_id: studio.IDENTITY, body: studio_dubbing.ApplyDubbing,
                  source_mode: Literal["dialogue", "captions"] = "dialogue"):
    require_local(request)
    service = studio_caption_dubbing.apply if source_mode == "captions" else studio_dubbing.apply
    return operation(service, project_id, body)


@router.post("/projects/{project_id}/effects/preview")
def preview_sound_effect(request: Request, project_id: studio.IDENTITY, body: EffectPreview):
    require_local(request)
    from app.main import APP_BUILD as running_build

    return operation(studio_effects.preview_effect, project_id, body, APP_VERSION, running_build)


@router.get("/projects/{project_id}/effects/{preview_id}/preview")
def sound_effect_preview_file(request: Request, project_id: studio.IDENTITY, preview_id: studio.IDENTITY):
    require_local(request)
    path = studio_effects.preview_path(project_id, preview_id) / "preview.wav"
    if not path.is_file():
        raise HTTPException(404, "Sound effect preview not found.")
    return FileResponse(path, media_type="audio/wav", headers={"X-Content-Type-Options": "nosniff"})


@router.post("/projects/{project_id}/effects/apply")
def apply_sound_effect(request: Request, project_id: studio.IDENTITY, body: EffectApply):
    require_local(request)
    return operation(studio_effects.apply_effect, project_id, body)


@router.post("/projects/{project_id}/effects/{clip_id}/review")
def review_sound_effect(request: Request, project_id: studio.IDENTITY, clip_id: studio.IDENTITY, body: ReviewClipRequest):
    require_local(request)
    return operation(studio_effects.review_effect, project_id, clip_id, body.revision)


@router.post("/projects/{project_id}/file-identities")
def import_file_identity(request: Request, project_id: studio.IDENTITY, file: UploadFile = File(...),
                         expected_fingerprint: str = Form("", max_length=80),
                         expected_signer: studio.IDENTITY | None = Form(None)):
    require_local(request)
    return operation(studio.reopen_file_identity, project_id, file.file, expected_fingerprint, expected_signer)


@router.get("/trusted-signers")
def trusted_signers(request: Request):
    require_local(request)
    return JSONResponse(operation(studio.trusted_signers), headers={"Cache-Control": "no-store"})


@router.post("/trusted-signers")
def confirm_signer(request: Request, body: TrustedSignerCreate):
    require_local(request)
    return operation(studio.update_trusted_signers, studio_signer_trust.confirm, body.name, body.fingerprint, studio.now())


@router.put("/trusted-signers/{signer_id}")
def replace_signer(request: Request, signer_id: studio.IDENTITY, body: TrustedSignerReplace):
    require_local(request)
    return operation(studio.update_trusted_signers, studio_signer_trust.replace,
                     signer_id, body.previous_fingerprint, body.fingerprint, studio.now())


@router.delete("/trusted-signers/{signer_id}")
def remove_signer(request: Request, signer_id: studio.IDENTITY, fingerprint: str):
    require_local(request)
    return operation(studio.update_trusted_signers, studio_signer_trust.remove, signer_id, fingerprint)


@router.get("/projects/{project_id}/assets/{asset_id}/identity")
def file_identity(request: Request, project_id: studio.IDENTITY, asset_id: studio.IDENTITY, package: bool = False):
    require_local(request)
    if not package:
        return JSONResponse(operation(studio.file_identity, project_id, asset_id), headers={"Cache-Control": "no-store"})
    target = studio.project_path(project_id) / f".file-identity-{uuid4().hex}.zip"
    try:
        operation(studio.export_file_identity, project_id, asset_id, target)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return FileResponse(target, filename="AudioEnhancerMAX File Identity.zip", media_type="application/zip",
                        headers={"Cache-Control": "no-store"}, background=BackgroundTask(target.unlink, missing_ok=True))


@router.post("/projects/{project_id}/assets/{asset_id}/approvals")
def approve_revision(request: Request, project_id: studio.IDENTITY, asset_id: studio.IDENTITY, body: ApproveRevision):
    require_local(request)
    return operation(studio.approve_revision, project_id, asset_id, body.revision, body.format, body.parents, body.official)


@router.post("/projects/{project_id}/assets/from-workspace")
def from_workspace(request: Request, project_id: studio.IDENTITY, body: WorkspaceSource):
    require_local(request)
    suffix = Path(body.name).suffix.lower()
    if suffix not in studio.MEDIA_EXTENSIONS:
        raise HTTPException(422, "Open a supported file in Home first.")
    source = UPLOAD_DIR / (body.file_id + suffix)
    if not source.is_file():
        raise HTTPException(404, "The original selected in Home is unavailable.")
    with source.open("rb") as stream:
        return operation(studio.import_asset, project_id, body.name, stream)


@router.post("/projects/{project_id}/assets/{asset_id}/relink")
def relink(request: Request, project_id: studio.IDENTITY, asset_id: studio.IDENTITY, file: UploadFile = File(...)):
    require_local(request)
    return operation(studio.import_asset, project_id, file.filename, file.file, asset_id)


@router.get("/projects/{project_id}/assets/{asset_id}/media")
def media(request: Request, project_id: studio.IDENTITY, asset_id: studio.IDENTITY, original: bool = False):
    require_local(request)
    item = operation(studio.read_asset, project_id, asset_id)
    first, canonical = operation(studio.available_paths, project_id, item)
    path = first if original else canonical
    mimetype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    if original and not item["video"]:
        return FileResponse(path, media_type=mimetype, filename=item["name"], headers={"X-Content-Type-Options": "nosniff"})
    return FileResponse(path, media_type=mimetype, headers={"X-Content-Type-Options": "nosniff"})


@router.get("/projects/{project_id}/assets/{asset_id}/transcript")
def transcript(request: Request, project_id: studio.IDENTITY, asset_id: studio.IDENTITY):
    require_local(request)
    return operation(studio.read_transcript, project_id, asset_id)


@router.post("/projects/{project_id}/captions/import")
def import_captions(request: Request, project_id: studio.IDENTITY, file: UploadFile = File(...),
                    asset_id: studio.IDENTITY | None = None):
    require_local(request)
    if asset_id:
        asset = operation(studio.read_asset, project_id, asset_id)
    else:
        operation(studio.get_project, project_id)
        asset = None
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".srt", ".vtt"}:
        raise HTTPException(422, "Choose an SRT or WebVTT subtitle file.")
    data = file.file.read(studio_captions.MAX_CAPTION_BYTES + 1)
    if len(data) > studio_captions.MAX_CAPTION_BYTES:
        raise HTTPException(413, "The subtitle file exceeds 4 MB.")
    digest = sha256(data).hexdigest()
    cues = operation(studio_captions.parse_subtitles, data, suffix[1:], digest)
    if asset:
        if any(cue["end"] > asset["duration"] + 1 / studio.RATE for cue in cues):
            raise HTTPException(422, "The subtitle file extends past the selected source. Import it at timeline times instead.")
        for cue in cues:
            cue["asset_id"] = asset_id
    return {"captions": cues}


@router.get("/projects/{project_id}/captions/{fmt}")
def export_captions(request: Request, project_id: studio.IDENTITY, fmt: studio_captions.SubtitleFormat,
                    revision: int | None = None, report: bool = False, preflight: bool = False):
    require_local(request)
    project = operation(studio.get_project, project_id, revision)
    cues, modes, assessment = studio.caption_export(project, fmt)
    if preflight:
        return JSONResponse(assessment, headers={"Cache-Control": "no-store"})
    if not cues:
        raise HTTPException(422, "There are no visible subtitles to export.")
    payload = studio_captions.format_subtitles(cues, fmt)
    downgraded = modes.count("cue_only_unrepresentable_words")
    if report:
        return JSONResponse(studio.caption_report(project, fmt, payload, modes, assessment),
                            headers={"Cache-Control": "no-store"})
    attached = {cue["asset_id"] for cue in cues if cue["asset_id"]}
    if any(cue["asset_id"] is None for cue in cues):
        audible = {track["id"] for track in project["tracks"] if not track["muted"]}
        attached.update(clip["asset_id"] for clip in project["clips"] if clip["track_id"] in audible)
    operation(studio.record_delivery, project, f"Exported {fmt.upper()} subtitles",
              f"{fmt}:{sha256(payload.encode('utf-8')).hexdigest()}", attached)
    return Response(payload, media_type="text/vtt" if fmt == "vtt" else "application/x-subrip",
                    headers={"Content-Disposition": f'attachment; filename="AudioEnhancerMAX-r{project["revision"]}.{fmt}"',
                             "Cache-Control": "no-store", "X-Subtitle-Timing-Downgraded": str(downgraded)})


PERSISTED_JOBS = {"render", "dubbing-comparison", "video-delivery", "voice-conversion", "split-stems"}


def _job_path(project_id: str, identity: str):
    return studio.project_path(project_id) / "production-jobs" / f"{identity}.json"


def job_info(project_id: str, identity: str) -> dict:
    with jobs_lock:
        job = jobs.get(identity)
        if job is not None and job["project_id"] == project_id:
            return dict(job)
    try:
        job = json.loads(_job_path(project_id, identity).read_bytes())
    except (OSError, ValueError):
        job = None
    if not job or job["project_id"] != project_id or job["id"] != identity:
        raise HTTPException(404, "Studio job not found.")
    if job["status"] == "running":
        job.update(status="interrupted", error="Studio closed while this job was running. Start the job again to reuse valid takes.")
    return job


def _wav_render(job: dict) -> bool:
    result = job.get("result") or {}
    return (job["kind"] == "render" and job["status"] == "complete" and result.get("extension") == "wav"
            and bool(result.get("report_sha256")))


@router.get("/projects/{project_id}/video-renders")
def list_video_renders(request: Request, project_id: studio.IDENTITY):
    require_local(request)
    operation(studio.get_project, project_id)
    paths = sorted(_job_path(project_id, "unused").parent.glob("*.json"), key=lambda path: path.stat().st_mtime, reverse=True)
    renders = []
    for path in paths[:150]:
        try:
            job = job_info(project_id, path.stem)
        except HTTPException as error:
            if error.status_code != 404:
                raise
            continue
        if _wav_render(job):
            renders.append({"id": job["id"], "revision": job["revision"], "seconds": job["result"]["duration"]})
    return {"renders": renders[:40]}


def execute_job(identity: str, project: dict, body: StudioJob, original: dict | None = None,
                source_render: dict | list[dict] | None = None):
    project_id = project["id"]
    root = studio.project_path(project_id) / "output"

    def update(progress):
        with jobs_lock:
            # Limit updates to meaningful progress increments.
            jobs[identity]["progress"] = round(min(progress, 0.98), 2)

    try:
        if body.kind in {"preview", "render", "consolidate"}:
            extension = {"preview": "wav", "consolidate": "zip"}.get(body.kind, body.format)
            destination = root / f"{identity}.{extension}"
            policy_report = None
            if body.kind == "consolidate":
                outcome = studio.consolidate(project, destination, update)
            elif body.delivery_policy:
                outcome, policy_report = studio_delivery_policy.render_archive(project, destination, extension, update)
            else:
                outcome = studio.render_audio(project, destination, extension, update)
            url = f"/api/studio/projects/{project_id}/jobs/{identity}/file"
            outcome.update(url=url, extension=extension)
            if body.kind == "render":
                asset_hashes = {item["id"]: item["sha256"] for item in project["assets"]}
                document = {field: project[field] for field in studio.StudioDocument.model_fields}
                atomic_json(root / f"{identity}.json", {
                    "schema_version": 1, "project_id": project_id, "revision": project["revision"],
                    "output_sha256": outcome["sha256"], "document": document,
                    "source_sha256": {key: asset_hashes[key] for key in
                                      dict.fromkeys(clip["asset_id"] for clip in project["clips"])},
                    "dialogue": studio_dialogue.dialogue_evidence(project),
                    "ai_governance": studio_dialogue.governance_report(project),
                    "sound_effects": studio_effects.effect_evidence(project),
                    **({"delivery_policy": policy_report} if policy_report else {}),
                })
                outcome["report_url"] = f"{url}?report=true"
                outcome["report_sha256"] = studio.sha256_file(root / f"{identity}.json")
                if policy_report:
                    outcome["delivery_policy"] = policy_report["delivery"]["result"]
                audible = {track["id"] for track in project["tracks"] if not track["muted"]}
                studio.record_delivery(project, "Rendered audio", f"{extension}:{outcome['sha256']}",
                                       {clip["asset_id"] for clip in project["clips"] if clip["track_id"] in audible})
        elif body.kind == "effect-comparison":
            outcome = studio_effects.compare_effects(project, body.scene_start, root, identity, update)
            url = f"/api/studio/projects/{project_id}/jobs/{identity}/file"
            outcome.update(
                with_url=f"{url}?variant=with", without_url=f"{url}?variant=without", report_url=f"{url}?report=true",
            )
        elif body.kind == "dubbing-comparison":
            from app.main import APP_BUILD as running_build

            service = studio_caption_dubbing if body.dubbing.source_mode == "captions" else studio_dubbing
            outcome = service.compare(project, body.scene_start, body.dubbing, identity, root,
                                      update, APP_VERSION, running_build)
            url = f"/api/studio/projects/{project_id}/jobs/{identity}/file"
            outcome.update(original_url=f"{url}?variant=original", dubbed_url=f"{url}?variant=dubbed",
                           report_url=f"{url}?report=true")
        elif body.kind == "revision-comparison":
            from app.main import APP_BUILD as running_build

            evidence = studio_comparison.compare(original, project, body.comparison, root, identity, update,
                                                 APP_VERSION, running_build)
            url = f"/api/studio/projects/{project_id}/jobs/{identity}/file"
            outcome = {
                "extension": "wav",
                "comparison_id": identity,
                "original_revision": evidence["original"]["revision"],
                "revision": project["revision"],
                "first_frame": evidence["first_frame"],
                "end_frame_exclusive": evidence["end_frame_exclusive"],
                "sample_rate_hz": evidence["sample_rate_hz"],
                "channel": evidence["channel"],
                "common_gain": evidence["common_gain"],
                "reconstruction_max_lsb": evidence["reconstruction_max_lsb"],
                "review_status": evidence["review_status"],
                "urls": {name: f"{url}?variant={name}" for name in studio_comparison.VARIANTS},
                "report_url": f"{url}?report=true",
                "report_sha256": studio.sha256_file(root / f"{identity}-comparison" / "report.json"),
                "review_url": f"/api/studio/projects/{project_id}/jobs/{identity}/listening-decision",
            }
        elif body.kind == "reviewer-delivery":
            outcome = studio_handoff.prepare_delivery(project, body.reviewer_delivery, root, identity, update)
            url = f"/api/studio/projects/{project_id}/jobs/{identity}/file"
            outcome.update(url=url, report_url=f"{url}?report=true",
                           preflight_url=f"{url}?report=true&detail=internal")
        elif body.kind == "fcpxml-delivery":
            outcome = studio_fcpxml.export_package(project, root, identity, update)
            url = f"/api/studio/projects/{project_id}/jobs/{identity}/file"
            outcome.update(url=url, report_url=f"{url}?report=true")
        elif body.kind == "video-delivery":
            outcome = studio_video_delivery.deliver(project, source_render, body.asset_id, body.video_delivery,
                                                    root, identity, update)
            url = f"/api/studio/projects/{project_id}/jobs/{identity}/file"
            outcome.update(url=url, report_url=f"{url}?report=true")
        elif body.kind == "signed-studio-wav":
            outcome = studio_credentials.sign(project, source_render, root, identity, APP_VERSION)
            url = f"/api/studio/projects/{project_id}/jobs/{identity}/file"
            outcome.update(url=url, report_url=f"{url}?report=true")
        elif body.kind == "audioseal-delivery":
            outcome = studio_audioseal.mark(project, source_render, root, identity, update)
            url = f"/api/studio/projects/{project_id}/jobs/{identity}/file"
            outcome.update(url=url, report_url=f"{url}?report=true")
        elif body.kind == "redacted-delivery":
            outcome = studio_redaction.render(project, body.redaction, root, identity, update)
            url = f"/api/studio/projects/{project_id}/jobs/{identity}/file"
            outcome.update(url=url, report_url=f"{url}?report=true",
                           internal_report_url=f"{url}?report=true&detail=internal")
        elif body.kind == "silences":
            outcome = studio.detect_silences(project_id, body.asset_id, update)
        elif body.kind == "voice-conversion":
            outcome = studio_voice_conversion.convert_asset(project_id, body.asset_id, body.voice_conversion, update)
        elif body.kind == "split-stems":
            outcome = studio_stems.split_asset(project_id, body.asset_id, update)
        elif body.kind == "isolate":
            outcome = studio.isolate_voice(project_id, body.asset_id, update)
        elif body.kind == "subtitles":
            outcome = studio.studio_subtitles(project, body.asset_id, update)
        elif body.kind == "captions":
            outcome = studio.generate_captions(project_id, body.asset_id, update)
        else:
            outcome = studio.studio_transcript(project_id, body.asset_id, update)
    except (ValueError, FileNotFoundError, LocalSpeechUnavailable, content_credentials.CredentialsUnavailable) as error:
        with jobs_lock:
            jobs[identity].update(status="error", error=str(error))
    except Exception:
        LOG.exception("Studio job %s failed", identity)
        with jobs_lock:
            jobs[identity].update(status="error", error="Studio could not finish this job. Check the local app log.")
    else:
        with jobs_lock:
            jobs[identity].update(status="complete", progress=1, result=outcome)
    finally:
        if body.kind in PERSISTED_JOBS:
            with jobs_lock:
                record = dict(jobs[identity])
            try:
                atomic_json(_job_path(project_id, identity), record)
            except OSError:
                LOG.exception("Could not retain Studio production job %s", identity)


@router.post("/projects/{project_id}/jobs", status_code=202)
def start_job(request: Request, project_id: studio.IDENTITY, body: StudioJob):
    require_local(request)
    source_render = None
    if body.kind in {"signed-studio-wav", "audioseal-delivery", "video-delivery"}:
        if body.kind == "video-delivery" and (body.asset_id is None or body.video_delivery is None):
            raise HTTPException(422, "Choose a video source and the alternate audio language.")
        if not body.render_job_id or body.format != "wav" or body.delivery_policy:
            raise HTTPException(422, "Select a completed Studio WAV render for this delivery.")
        project = operation(studio_dialogue.current_project, project_id, body.revision)
        source_render = job_info(project_id, body.render_job_id)
        if not _wav_render(source_render) or source_render["revision"] != body.revision:
            raise HTTPException(409, "Render the current revision as WAV before preparing this delivery.")
        if body.kind == "video-delivery":
            identities = [body.render_job_id, *(item.render_job_id for item in body.video_delivery.additional_tracks)]
            if len(set(identities)) != len(identities):
                raise HTTPException(422, "Choose a distinct saved WAV for each language.")
            additional = [job_info(project_id, identity) for identity in identities[1:]]
            if any(not _wav_render(job) or job["revision"] > body.revision for job in additional):
                raise HTTPException(409, "Choose completed Studio WAV renders from this project.")
            source_render = [source_render, *additional]
    elif body.delivery_policy:
        if body.kind != "render":
            raise HTTPException(422, "The selected delivery policy only applies to an audio render.")
        project = operation(studio_dialogue.current_project, project_id, body.revision)
        evidence = studio_delivery_policy.archive_preflight(project, body.format)
        if evidence["result"] != "pass":
            raise HTTPException(422, f"WAV archive preflight blocked. Check {studio_delivery_policy.unmet_rules(evidence)}.")
    elif body.kind == "redacted-delivery":
        if body.redaction is None or body.format != "wav":
            raise HTTPException(422, "Choose silence intervals and the WAV delivery format.")
        project = operation(studio_dialogue.current_project, project_id, body.revision)
        operation(studio_redaction.checked_ranges, project, body.redaction)
    elif body.kind == "reviewer-delivery":
        if body.reviewer_delivery is None or not body.reviewer_delivery.disclosure_reviewed:
            raise HTTPException(422, "Confirm that the intended recipient may receive the complete Studio package.")
        project = operation(studio_dialogue.current_project, project_id, body.revision)
    elif body.kind == "voice-conversion":
        if body.voice_conversion is None:
            raise HTTPException(422, "Choose an authorized RVC target.")
        project = operation(studio_dialogue.current_project, project_id, body.revision)
    elif body.kind == "dubbing-comparison":
        if body.dubbing is None:
            raise HTTPException(422, "Enter the localized dialogue for this scene.")
        project = operation(studio_dialogue.current_project, project_id, body.revision)
    else:
        project = operation(studio.get_project, project_id, body.revision)
    original = None
    if body.kind == "revision-comparison":
        if body.comparison is None:
            raise HTTPException(422, "Choose an original revision and a listening interval.")
        original = operation(studio.get_project, project_id, body.comparison.original_revision)
        operation(studio_comparison.frame_window, original, project, body.comparison)
    if body.kind in {"transcribe", "silences", "subtitles", "captions", "isolate", "split-stems", "voice-conversion"}:
        if body.asset_id is None:
            raise HTTPException(422, "Select a clip first.")
        operation(studio.read_asset, project_id, body.asset_id)
    identity = uuid4().hex
    with jobs_lock:
        if body.kind == "captions" and any(
            job["project_id"] == project_id and job["kind"] == body.kind and job.get("asset_id") == body.asset_id
            and job["status"] == "running" for job in jobs.values()
        ):
            raise HTTPException(409, "Subtitles are already being generated for this audio source.")
        if sum(job["status"] == "running" for job in jobs.values()) >= 2:
            raise HTTPException(429, "Studio is busy. Try again after a job completes.")
        for stale in list(jobs)[:-64]:
            if jobs[stale]["status"] != "running":
                del jobs[stale]
        jobs[identity] = {"id": identity, "project_id": project_id, "kind": body.kind, "asset_id": body.asset_id,
                          "status": "running", "progress": 0, "revision": body.revision}
    if body.kind in PERSISTED_JOBS:
        try:
            atomic_json(_job_path(project_id, identity), job_info(project_id, identity))
        except OSError as error:
            with jobs_lock:
                jobs.pop(identity, None)
            raise HTTPException(507, "Studio could not save the render job. Check local storage.") from error
    executor.submit(execute_job, identity, project, body, original, source_render)
    return job_info(project_id, identity)


@router.get("/projects/{project_id}/jobs/{identity}")
def status(request: Request, project_id: studio.IDENTITY, identity: studio.IDENTITY):
    require_local(request)
    return job_info(project_id, identity)


@router.post("/projects/{project_id}/jobs/{identity}/listening-decision")
def listening_decision(request: Request, project_id: studio.IDENTITY, identity: studio.IDENTITY,
                       body: studio_comparison.ListeningDecision):
    require_local(request)
    info = job_info(project_id, identity)
    if info["kind"] != "revision-comparison" or info["status"] != "complete":
        raise HTTPException(404, "Render a Studio revision comparison first.")
    if not listening_review_slot.acquire(blocking=False):
        raise HTTPException(429, "Wait for the current listening decision to finish.")
    try:
        operation(studio_dialogue.current_project, project_id, info["revision"])
        receipt = operation(studio_comparison.listening_review, project_id, identity, info["result"], body)
    finally:
        listening_review_slot.release()
    return JSONResponse(receipt, headers={"Cache-Control": "no-store"})


@router.get("/projects/{project_id}/jobs/{identity}/listening-decision")
def download_listening_decision(request: Request, project_id: studio.IDENTITY, identity: studio.IDENTITY,
                               bundle: bool = False):
    require_local(request)
    root = operation(studio.project_path, project_id) / "output" / f"{identity}-comparison"
    path = root / "listening-decision.json"
    if not path.is_file() or path.is_symlink():
        raise HTTPException(404, "A signed listening decision is unavailable.")
    if bundle:
        if not listening_review_slot.acquire(blocking=False):
            raise HTTPException(429, "Wait for the current listening decision to finish.")
        stage = None
        try:
            stage = TemporaryDirectory(prefix="aem-studio-listening-")
            package = Path(stage.name) / "Studio-listening-evidence.zip"
            operation(studio_listening_package.create_package, root, package)
        except BaseException:
            if stage is not None:
                stage.cleanup()
            raise
        finally:
            listening_review_slot.release()
        return FileResponse(package, media_type="application/zip", filename=package.name,
                            background=BackgroundTask(stage.cleanup),
                            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
    return FileResponse(path, media_type="application/json", filename="Studio-listening-decision.json",
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/projects/{project_id}/jobs/{identity}/file")
def file(request: Request, project_id: studio.IDENTITY, identity: studio.IDENTITY, report: bool = False,
         variant: Literal["with", "without", "original", "dubbed", "revision", "residual"] | None = None,
         detail: Literal["public", "internal"] = "public"):
    require_local(request)
    info = job_info(project_id, identity)
    result = info.get("result", {})
    extension = result.get("extension")
    if info["status"] != "complete" or not extension or (report and not result.get("report_url")):
        raise HTTPException(404, "Studio output is unavailable.")
    variants = {"effect-comparison": {"with", "without"}, "dubbing-comparison": {"original", "dubbed"},
                "revision-comparison": set(studio_comparison.VARIANTS)}
    if not report and variant not in variants.get(info["kind"], {None}):
        raise HTTPException(404, "Select an available Studio output.")
    if report:
        extension = "json"
    suffix = f"-{variant}" if variant and not report else ""
    root = studio.project_path(project_id) / "output"
    if detail == "internal" and (info["kind"] not in {"redacted-delivery", "reviewer-delivery"} or not report):
        raise HTTPException(404, "An internal report is unavailable for this output.")
    if info["kind"] == "reviewer-delivery":
        name = "project.zip" if not report else "internal-preflight.json" if detail == "internal" else "receipt.json"
        path = root / f"{identity}-reviewer" / name
        if not path.is_file() or path.is_symlink():
            raise HTTPException(404, "The reviewer package or evidence was removed.")
        return FileResponse(path, media_type="application/json" if report else "application/zip",
                            filename=f"Studio-r{info['revision']}-reviewer-{name}",
                            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
    if info["kind"] == "fcpxml-delivery":
        path = root / f"{identity}-fcpxml" / ("report.json" if report else "timeline.zip")
        if not path.is_file():
            raise HTTPException(404, "The FCPXML exchange package was removed.")
        return FileResponse(
            path, media_type="application/json" if report else "application/zip",
            filename=f"AudioEnhancerMAX-Studio-r{info['revision']}-FCPXML.{extension}",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )
    if info["kind"] == "audioseal-delivery":
        path = root / f"{identity}-audioseal" / ("report.json" if report else "marked.wav")
        if not path.is_file():
            raise HTTPException(404, "The marked Studio WAV was removed.")
        return FileResponse(
            path, media_type="application/json" if report else "audio/wav",
            filename=f"AudioEnhancerMAX-Studio-r{info['revision']}-marked.{extension}",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )
    if info["kind"] == "signed-studio-wav":
        path = root / f"{identity}-credentials" / ("report.json" if report else "signed.wav")
        if not path.is_file():
            raise HTTPException(404, "The signed Studio delivery was removed.")
        return FileResponse(
            path, media_type="application/json" if report else "audio/wav",
            filename=f"AudioEnhancerMAX-Studio-r{info['revision']}-credentials.{extension}",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )
    if info["kind"] == "redacted-delivery":
        path = root / f"{identity}-redaction" / (f"{detail}.json" if report else "delivery.wav")
        if not path.is_file():
            raise HTTPException(404, "The minimized delivery was removed.")
        return FileResponse(
            path, media_type="application/json" if report else "audio/wav",
            filename=f"AudioEnhancerMAX-minimized-{path.name}",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )
    if info["kind"] == "revision-comparison":
        path = root / f"{identity}-comparison" / ("report.json" if report else f"{variant}.wav")
        if not path.is_file():
            raise HTTPException(404, "The comparison output was removed.")
        filename = f"Studio-r{result['original_revision']}-r{info['revision']}-{path.name}"
        return FileResponse(path, media_type="application/json" if report else "audio/wav", filename=filename,
                            content_disposition_type="attachment" if report else "inline",
                            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
    path = root / f"{identity}{suffix}.{extension}"
    if not path.is_file():
        raise HTTPException(404, "The exported file was removed.")
    filename = None if info["kind"] == "preview" else f"AudioEnhancerMAX-Project-r{info['revision']}{suffix}.{extension}"
    mimetype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return FileResponse(path, media_type=mimetype, filename=filename, headers={"X-Content-Type-Options": "nosniff"})
