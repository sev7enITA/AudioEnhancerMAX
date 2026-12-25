"""Local-only API for the voice production tools."""

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from app.services import folder_intake, local_dictation, longform_voice, manuscript_import, model_workspace, studio_dubbing, studio_stems, studio_voice_conversion, voice_design, voice_profile_bundle
from app.services.artifact_store import sha256_file
from app.services.project_studio_routes import operation, require_local

router = APIRouter(prefix="/api/voice-production")


@router.get("/models")
def list_models(request: Request, verify: bool = False):
    require_local(request)
    return operation(model_workspace.inventory, verify)


@router.post("/models/stems/install")
def install_stem_model(request: Request):
    require_local(request)
    return operation(studio_stems.install)


@router.get("/conversion/targets")
def conversion_targets(request: Request):
    require_local(request)
    return studio_voice_conversion.targets()


@router.post("/design")
def design_voice(request: Request, body: voice_design.DesignRequest):
    require_local(request)
    return operation(voice_design.preview, body)


@router.get("/design/{identity}/preview.wav")
def audition(request: Request, identity: str):
    require_local(request)
    data = operation(voice_design.load, identity, saved=False)
    original = voice_design.folder(identity) / "reference.wav"
    if not original.is_file() or sha256_file(original) != data["reference_sha256"]:
        raise HTTPException(409, "The auditioned reference changed.")
    return FileResponse(original, media_type="audio/wav", headers={"Cache-Control": "no-store"})


class AcceptDesign(BaseModel):
    reference_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


@router.post("/design/{identity}/accept")
def accept(request: Request, identity: str, body: AcceptDesign):
    require_local(request)
    return operation(voice_design.accept, identity, body.reference_sha256)


@router.get("/narration")
def list_books(request: Request):
    require_local(request)
    return {"jobs": operation(longform_voice.recent), "voices": list(studio_dubbing.selected_voices().values())}


@router.post("/narration/import")
def import_manuscript(request: Request, file: UploadFile = File(...)):
    require_local(request)
    return operation(manuscript_import.preview, file.filename or "", file.file.read(manuscript_import.MAX_BYTES + 1))


@router.post("/narration", status_code=202)
def render_book(request: Request, body: longform_voice.BookRequest):
    require_local(request)
    return operation(longform_voice.create, body)


@router.post("/narration/{identity}/resume", status_code=202)
def resume_book(request: Request, identity: str):
    require_local(request)
    operation(longform_voice.enqueue, identity)
    return operation(longform_voice.status, identity)


@router.get("/narration/{identity}/book.zip")
def book_zip(request: Request, identity: str):
    require_local(request)
    path = operation(longform_voice.download, identity)
    return FileResponse(path, filename="AudioEnhancerMAX-Chapters.zip", media_type="application/zip")


@router.post("/narration/{identity}/book.m4b")
def book_m4b(request: Request, identity: str):
    require_local(request)
    path = operation(longform_voice.materialize_m4b, identity)
    return FileResponse(path, filename="AudioEnhancerMAX-Audiobook.m4b", media_type="audio/mp4")


class WatchRequest(BaseModel):
    token: str = Field(pattern=r"^[0-9a-f]{32}$")
    file: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


@router.post("/folder/scan")
def scan_folder(request: Request, body: WatchRequest):
    require_local(request)
    return {"files": operation(folder_intake.scan, body.token)}


@router.post("/folder/ingest")
def ingest_folder_file(request: Request, body: WatchRequest):
    require_local(request)
    if not body.file:
        raise HTTPException(422, "Choose a stable recording.")
    return operation(folder_intake.ingest, body.token, body.file)


@router.post("/folder/stop")
def stop_folder(request: Request, body: WatchRequest):
    require_local(request)
    operation(folder_intake.stop, body.token)
    return {"stopped": True}


@router.get("/dictation")
def list_dictation(request: Request):
    require_local(request)
    return {"recordings": operation(local_dictation.recent)}


@router.post("/dictation", status_code=201)
def stage_dictation(request: Request, file: UploadFile = File(...)):
    require_local(request)
    return operation(local_dictation.stage, file.file)


@router.post("/dictation/{identity}/transcribe")
def transcribe_dictation(request: Request, identity: str):
    require_local(request)
    return operation(local_dictation.transcribe, identity)


@router.post("/profiles/{identity}/withdraw-consent")
def withdraw_profile_consent(request: Request, identity: str):
    from app.services.voice_profiles import revoke_voice_profile

    require_local(request)
    return operation(revoke_voice_profile, identity)


@router.get("/profiles/{identity}/bundle")
def export_profile_bundle(request: Request, identity: str):
    require_local(request)
    return Response(operation(voice_profile_bundle.export, identity), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="AudioEnhancerMAX-voice.zip"',
                             "Cache-Control": "no-store"})


@router.post("/profiles/import")
def import_profile_bundle(request: Request, permission: bool = Form(...), file: UploadFile = File(...)):
    require_local(request)
    return operation(voice_profile_bundle.import_profile, file.file.read(voice_profile_bundle.MAX_BYTES + 1), permission)
