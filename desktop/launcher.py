"""macOS desktop launcher for the local AudioEnhancerMAX server."""

from __future__ import annotations

import fcntl
import json
import logging
import multiprocessing
import os
from pathlib import Path
import plistlib
import signal
import socket
import sys
import threading
import urllib.error
import urllib.request
from urllib.parse import urlencode


from app.release import (
    APP_NAME, APP_VERSION, APP_BUILD, DEFAULT_PORT, BUNDLE_IDENTIFIER, RELEASE_CHANNEL,
)

_OFFLINE_PROFILE = """(version 1)
(allow default)
(deny network-outbound)
(allow network-outbound (remote ip "localhost:*"))"""


def _launch_offline(distribution: str, arguments: list[str] | None = None) -> None:
    if sys.platform != "darwin" or distribution != "direct" or not getattr(sys, "frozen", False):
        raise SystemExit("Offline launch is available in the packaged direct macOS app.")
    environment = {**os.environ, "AEMAX_OFFLINE_PROFILE": "1", "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    executable = str(Path(sys.executable).resolve())
    try:
        os.execve("/usr/bin/sandbox-exec",
                  ["sandbox-exec", "-p", _OFFLINE_PROFILE, executable, *(arguments or [])], environment)
    except OSError as exc:
        raise SystemExit("The macOS offline network profile could not start.") from exc


def _verify_offline_policy(distribution: str) -> None:
    from app.offline_policy import unix_socket_denial_observed

    if (distribution != "direct" or not getattr(sys, "frozen", False)
            or not unix_socket_denial_observed()):
        raise SystemExit("AudioEnhancerMAX could not verify the Offline sandbox. Launch the direct Mac app with --offline.")


def _bundle_metadata() -> tuple[str, str]:
    """Return the version/build advertised by the installed app bundle."""
    version = APP_VERSION
    build = APP_BUILD
    if not getattr(sys, "frozen", False):
        return version, build

    info_plist = Path(sys.executable).resolve().parents[1] / "Info.plist"
    try:
        with info_plist.open("rb") as stream:
            bundle_info = plistlib.load(stream)
        version = str(bundle_info.get("CFBundleShortVersionString", version))
        build = str(bundle_info.get("CFBundleVersion", build))
    except (OSError, ValueError, plistlib.InvalidFileException):
        logging.exception("Could not read version metadata from %s", info_plist)
    return version, build


def _distribution_channel() -> str:
    configured = os.getenv("AEMAX_DISTRIBUTION")
    if configured:
        return configured
    if getattr(sys, "frozen", False):
        info_plist = Path(sys.executable).resolve().parents[1] / "Info.plist"
        try:
            with info_plist.open("rb") as stream:
                return str(plistlib.load(stream).get("AEMAXDistribution", "direct"))
        except (OSError, ValueError, plistlib.InvalidFileException):
            pass
    return "direct"


def _support_dir(distribution: str) -> Path:
    # App Sandbox transparently redirects the normal user Library into this
    # app's container. Adding Library/Containers manually would therefore
    # create a duplicated container path inside the real container.
    configured = os.getenv("AEMAX_DATA_DIR") if distribution == "direct" else None
    path = (
        Path(configured).expanduser() if configured
        else Path.home() / "Library" / "Application Support" / APP_NAME
    )
    path.mkdir(parents=True, exist_ok=True)
    return path


def _configure_logging(_distribution: str) -> Path:
    log_dir = Path.home() / "Library" / "Logs" / APP_NAME
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "launcher.log"
    logging.basicConfig(
        filename=log_path,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    return log_path


def _health_url(port: int) -> str:
    return f"http://127.0.0.1:{port}/api/health"


def _frontend_url(port: int) -> str:
    version, build = _bundle_metadata()
    query = urlencode({"version": version, "build": build, "channel": RELEASE_CHANNEL})
    return f"http://127.0.0.1:{port}/?{query}"


def _is_audioenhancermax(port: int, timeout: float = 1.0) -> bool:
    try:
        with urllib.request.urlopen(_health_url(port), timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
        version, build = _bundle_metadata()
        return (
            payload.get("app") == "AudioEnhancerMAX by Fabrizio Degni"
            and payload.get("version") == version
            and payload.get("build") == build
            and payload.get("release_channel") == RELEASE_CHANNEL
        )
    except (OSError, ValueError, urllib.error.URLError):
        return False


def _port_available(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _select_port() -> int:
    configured = int(os.getenv("AEMAX_PORT", str(DEFAULT_PORT)))
    if _port_available(configured):
        return configured
    if _is_audioenhancermax(configured):
        return configured

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _read_running_port(state_path: Path) -> int | None:
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
        return int(state["port"])
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None


def _write_state(state_path: Path, port: int) -> None:
    version, build = _bundle_metadata()
    state_path.write_text(
        json.dumps(
            {
                "app": APP_NAME,
                "version": version,
                "build": build,
                "release_channel": RELEASE_CHANNEL,
                "pid": os.getpid(),
                "port": port,
                "url": _frontend_url(port),
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def main() -> int:
    if sys.argv[1:2] == ["--manuscript-pdf"]:
        from app.services.manuscript_import import pdf_worker

        return pdf_worker()
    if sys.argv[1:2] == ["--voice-production-mcp"]:
        from desktop.voice_production_mcp import main as serve_voice_production

        return serve_voice_production(sys.argv[2:])
    multiprocessing.freeze_support()
    if sys.argv[1:2] == ["--verify-offline-inventory"]:
        from app.services.offline_inventory import main as verify_inventory

        return verify_inventory(sys.argv[2:])
    if sys.argv[1:2] == ["--low-cut-bounce"]:
        from app.services.low_cut_bounce import main as low_cut_bounce

        return low_cut_bounce(sys.argv[2:])
    if sys.argv[1:2] == ["--verify-studio-handoff"]:
        from app.services.studio_handoff import main as verify_handoff

        return verify_handoff(sys.argv[2:])
    if sys.argv[1:2] == ["--review-studio-handoff"]:
        from app.services.studio_reviewer_response import main as review_handoff

        return review_handoff(sys.argv[2:])
    if sys.argv[1:2] == ["--verify-listening-evidence"]:
        from app.services.studio_listening_package import main as verify_listening

        return verify_listening(sys.argv[2:])
    if sys.argv[1:2] == ["--verify-conversation-report"]:
        from app.services.dialogue_conversation_receipt import main as verify_conversation

        return verify_conversation(sys.argv[2:])
    if sys.argv[1:2] == ["--wave-structure"]:
        from app.services.wave_structure import main as inspect_wave

        return inspect_wave(sys.argv[2:])
    if sys.argv[1:2] == ["--c2pa-csr"]:
        if _distribution_channel() == "app-store":
            raise SystemExit("C2PA Keychain enrollment is available in the direct Mac build.")
        from desktop.c2pa_enrollment import write_certificate_request

        return write_certificate_request(sys.argv[2:], _support_dir("direct"))
    if sys.argv[1:2] == ["--c2pa-preflight"]:
        from desktop.c2pa_enrollment import check_certificate_request

        return check_certificate_request(sys.argv[2:])
    if sys.argv[1:2] == ["--speech-screening"]:
        distribution = _distribution_channel()
        if os.getenv("AEMAX_OFFLINE_PROFILE") != "1":
            _launch_offline(distribution, sys.argv[1:])
        _verify_offline_policy(distribution)
        from app.services.speech_screening import main as speech_screening

        return speech_screening(sys.argv[2:])
    app_version, app_build = _bundle_metadata()
    os.environ.setdefault("AEMAX_BUILD_NUMBER", app_build)
    distribution = _distribution_channel()
    os.environ.setdefault("AEMAX_DISTRIBUTION", distribution)
    if sys.argv[1:] == ["--offline"]:
        _launch_offline(distribution)
    offline = os.getenv("AEMAX_OFFLINE_PROFILE") == "1"
    if offline:
        _verify_offline_policy(distribution)
    if distribution == "app-store":
        os.environ.setdefault("AEMAX_APP_STORE", "1")
    support_dir = _support_dir(distribution)
    log_path = _configure_logging(distribution)
    lock_path = support_dir / "desktop.lock"
    state_path = support_dir / "server.json"

    lock_file = lock_path.open("a+")
    try:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        if offline:
            raise SystemExit("Quit the current AudioEnhancerMAX instance before starting Offline mode.")
        running_port = _read_running_port(state_path)
        if running_port and _is_audioenhancermax(running_port):
            from desktop.native_window import activate_existing_application

            activate_existing_application(BUNDLE_IDENTIFIER)
            return 0
        logging.error("Another desktop instance owns the launcher lock")
        return 1

    os.environ.setdefault("AEMAX_DATA_DIR", str(support_dir))
    os.environ.setdefault("AEMAX_DESKTOP", "1")

    port = _select_port()
    if not _port_available(port) and _is_audioenhancermax(port):
        if offline:
            raise SystemExit("Use an unused port for Offline mode or quit the current instance.")
        from desktop.native_window import activate_existing_application

        activate_existing_application(BUNDLE_IDENTIFIER)
        return 0

    _write_state(state_path, port)
    logging.info("Starting %s %s on port %s; log file: %s", APP_NAME, APP_VERSION, port, log_path)

    import uvicorn
    from app.main import app as fastapi_app
    from desktop.native_window import run_native_application

    server = uvicorn.Server(
        uvicorn.Config(
            fastapi_app,
            host="127.0.0.1",
            port=port,
            log_level="info",
            access_log=False,
        )
    )

    server_thread = threading.Thread(
        target=server.run,
        name="AudioEnhancerMAX server",
        daemon=True,
    )

    def request_shutdown(signum: int, _frame: object) -> None:
        logging.info("Received signal %s; stopping local server", signum)
        server.should_exit = True
        try:
            from AppKit import NSApplication

            NSApplication.sharedApplication().terminate_(None)
        except Exception:
            logging.exception("Could not terminate the native application after signal %s", signum)

    signal.signal(signal.SIGTERM, request_shutdown)
    signal.signal(signal.SIGINT, request_shutdown)

    def cleanup_state() -> None:
        try:
            current = json.loads(state_path.read_text(encoding="utf-8"))
            if current.get("pid") == os.getpid():
                state_path.unlink(missing_ok=True)
        except (OSError, ValueError, json.JSONDecodeError):
            pass

    try:
        server_thread.start()
        run_native_application(
            app_name=APP_NAME,
            app_version=app_version,
            build_number=app_build,
            distribution=distribution,
            frontend_url=_frontend_url(port),
            health_check=lambda: _is_audioenhancermax(port),
            server=server,
            server_thread=server_thread,
            shutdown_callback=cleanup_state,
        )
    finally:
        server.should_exit = True
        if server_thread.is_alive():
            server_thread.join(timeout=10.0)
        cleanup_state()
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        lock_file.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
