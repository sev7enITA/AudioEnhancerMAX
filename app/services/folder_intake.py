"""Read stable recordings from a folder expressly picked in the native window."""

from dataclasses import dataclass, field
from hashlib import sha256
import os
from pathlib import Path
import stat
from tempfile import TemporaryFile
from threading import RLock
from time import monotonic
from uuid import uuid4

import av
from starlette.datastructures import UploadFile

from app.config import ALLOWED_EXTENSIONS, MAX_FILE_SIZE_MB

LOCK = RLock()


@dataclass
class Watch:
    token: str
    fd: int
    label: str
    observed: dict = field(default_factory=dict)
    files: dict = field(default_factory=dict)
    imported: set = field(default_factory=set)
    copying: set = field(default_factory=set)
    in_flight: set = field(default_factory=set)


watch: Watch | None = None


def register_native(folder: Path) -> dict:
    global watch
    descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    with LOCK:
        if watch is not None:
            os.close(watch.fd)
        watch = Watch(uuid4().hex, descriptor, folder.name)
        _scan(watch)
        return {"token": watch.token, "label": watch.label}


def _get(token: str) -> Watch:
    if watch is None or watch.token != token:
        raise ValueError("Choose a folder in the native app to start monitoring.")
    return watch


def _identity(info) -> tuple:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _scan(current: Watch) -> list[dict]:
    now = monotonic()
    observed, files = {}, {}
    with os.scandir(current.fd) as entries:
        for entry in entries:
            if len(observed) >= 500 or Path(entry.name).suffix.lower() not in ALLOWED_EXTENSIONS:
                continue
            try:
                info = entry.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= MAX_FILE_SIZE_MB * 1024**2:
                continue
            revision = _identity(info)
            prior = current.observed.get(entry.name)
            first = prior[1] if prior and prior[0] == revision else now
            observed[entry.name] = (revision, first)
            if now - first >= 3:
                key = sha256(f"{entry.name!r}:{revision}".encode()).hexdigest()
                files[key] = (entry.name, revision)
    current.observed = observed
    current.files = files
    return [{"id": key, "name": name} for key, (name, _) in files.items()]


def scan(token: str) -> list[dict]:
    with LOCK:
        return _scan(_get(token))


def stop(token: str) -> None:
    global watch
    with LOCK:
        current = _get(token)
        os.close(current.fd)
        watch = None


def ingest(token: str, identity: str) -> dict:
    from app.main import upload_file

    with LOCK:
        current = _get(token)
        selected = current.files.get(identity)
        if selected is None or identity in current.in_flight:
            raise ValueError("Wait for a complete file in the selected folder.")
        name, revision = selected
        source = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=current.fd)
        current.in_flight.add(identity)
    claimed = None
    try:
        with os.fdopen(source, "rb") as original, TemporaryFile() as staging:
            if _identity(os.fstat(original.fileno())) != revision:
                raise ValueError("This file changed. Wait for the next scan.")
            hashed = sha256()
            size = 0
            for block in iter(lambda: original.read(1024**2), b""):
                size += len(block)
                if size > revision[2]:
                    raise ValueError("The recording is still being copied.")
                staging.write(block)
                hashed.update(block)
            if size != revision[2] or _identity(os.fstat(original.fileno())) != revision:
                raise ValueError("The recording is still being copied.")
            digest = hashed.hexdigest()
            with LOCK:
                _get(token)
                if digest in current.imported:
                    return {"duplicate": True}
                if digest in current.copying:
                    raise ValueError("An identical recording is already being imported. Try again shortly.")
                current.copying.add(digest)
                claimed = digest
            staging.seek(0)
            try:
                with av.open(staging, mode="r") as media:
                    if not media.streams.audio:
                        raise ValueError("No audio stream in the monitored file.")
            except av.error.FFmpegError as error:
                raise ValueError("The monitored file could not be decoded.") from error
            staging.seek(0)
            result = upload_file(UploadFile(staging, filename=name, size=size))
            with LOCK:
                current.imported.add(digest)
            return result
    finally:
        with LOCK:
            current.in_flight.discard(identity)
            if claimed is not None:
                current.copying.discard(claimed)
