"""Measure the local macOS Offline profile at its process boundary."""
import errno
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory


def unix_socket_denial_observed() -> bool:
    """Check a socket owned by this process, without an off-device address."""
    if sys.platform != "darwin":
        return False

    try:
        # Keep the address below the macOS UNIX-domain socket path limit.
        with TemporaryDirectory(prefix="aemax-", dir="/tmp") as directory:
            address = str(Path(directory) / "offline-check")
            with socket.socket(socket.AF_UNIX) as server, socket.socket(socket.AF_UNIX) as client:
                server.bind(address)
                server.listen(1)
                client.settimeout(0.25)
                try:
                    client.connect(address)
                except OSError as error:
                    return error.errno == errno.EPERM
    except OSError:
        return False
    return False
