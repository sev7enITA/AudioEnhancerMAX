"""
AudioEnhancerMAX by Fd - Cluster Manager (Orchestrator)
Manages distributed audio processing across network devices.
Handles worker discovery, chunk splitting, parallel dispatch, and reassembly.
"""
import asyncio
import io
import json
import logging
import os
import socket
import ssl
import threading
import time
from collections import OrderedDict
from ipaddress import IPv4Address, IPv4Interface
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import httpx
import numpy as np
import psutil
import soundfile as sf

from app.config import DATA_DIR

logger = logging.getLogger(__name__)

# Discovery port for UDP broadcast (workers -> server)
DISCOVERY_PORT = 9999
DISCOVERY_MAGIC = b"AEMAX_DISCOVER"
# Server announcement port (server -> workers)
SERVER_ANNOUNCE_PORT = 9998
SERVER_MAGIC = b"AEMAX_SERVER"
WORKER_API_PORT = 8877

# DSP-only filters that can be offloaded to workers
OFFLOADABLE_FILTERS = {
    "remove_noise", "auto_eq", "studio_sound",
}

# Filters requiring heavy ML models - NEVER offload these
LOCAL_ONLY_FILTERS = {
    "remove_filler_words", "eliminate_hesitations", "remove_stuttering",
    "keep_music",  # Demucs
}


class WorkerInfo:
    """Represents a connected edge compute worker."""

    def __init__(self, ip: str, port: int = WORKER_API_PORT):
        self.ip = ip
        self.port = port
        self.name = ""
        self.device_model = ""
        self.cpu_cores = 0
        self.ram_gb = 0.0
        self.available_filters = []
        self.benchmark_score = 0.0  # chunks/second
        self.status = "unknown"  # online, busy, offline
        self.last_seen = 0.0
        self.last_probe = 0.0
        self.tasks_completed = 0
        self.total_processing_seconds = 0.0
        self.current_task = None
        self.mobile_id: str | None = None

    @property
    def url(self) -> str:
        return f"https://{self.ip}:{self.port}"

    def to_dict(self) -> dict:
        return {
            "mobile_id": self.mobile_id,
            "ip": self.ip,
            "port": self.port,
            "name": self.name,
            "device_model": self.device_model,
            "cpu_cores": self.cpu_cores,
            "ram_gb": self.ram_gb,
            "available_filters": self.available_filters,
            "benchmark_score": self.benchmark_score,
            "status": self.status,
            "last_seen": self.last_seen,
            "tasks_completed": self.tasks_completed,
            "avg_speed": round(
                self.total_processing_seconds / max(1, self.tasks_completed), 2
            ),
            "current_task": self.current_task,
        }


class ClusterManager:
    """Orchestrates distributed audio processing across edge workers."""

    def __init__(self):
        self._workers: Dict[str, WorkerInfo] = OrderedDict()
        self._lock = threading.Lock()
        self._discovery_thread: Optional[threading.Thread] = None
        self._announce_thread: Optional[threading.Thread] = None
        self._running = False

    def _worker_snapshot(self) -> list[WorkerInfo]:
        with self._lock:
            return list(self._workers.values())

    @property
    def worker_count(self) -> int:
        return len(self._worker_snapshot()) + len(self._mobile_workers(time.time()))

    @property
    def online_workers(self) -> List[WorkerInfo]:
        now = time.time()
        legacy = [
            w for w in self._worker_snapshot()
            if w.status in ("online", "busy") and (now - w.last_seen) < 30
        ]
        return legacy + self._mobile_workers(now)

    def _mobile_workers(self, now: float) -> List[WorkerInfo]:
        from app.config import APP_STORE_MODE
        from app.services.runtime_settings import external_service_allowed
        if APP_STORE_MODE or not external_service_allowed("trusted-lan"):
            return []

        from desktop.companion.control import current
        gateway = current()
        if gateway is None:
            return []
        peers = {peer["id"]: peer for peer in gateway.connected_devices()}
        workers = []
        for device in gateway.worker.active():
            peer = peers.get(device, {})
            assessment = peer.get("assessment", {})
            worker = WorkerInfo("127.0.0.1", 0)
            worker.mobile_id = device
            worker.name = peer.get("name", "Mobile companion")
            worker.device_model = assessment.get("model", worker.name)
            worker.cpu_cores = peer.get("cores", 0)
            worker.ram_gb = (assessment.get("ram_bytes") or 0) / (1024 ** 3)
            worker.platform = "mobile"
            worker.available_filters = ["auto_eq"]
            stats = gateway.worker.describe(device)
            worker.status = stats["status"]
            worker.tasks_completed = stats["tasks_completed"]
            worker.current_task = "Voice EQ" if worker.status == "busy" else None
            worker.last_seen = now
            workers.append(worker)
        return workers

    def start(self):
        """Start discovery listener and server announcer."""
        if self._running:
            return
        self._running = True
        self._discovery_thread = threading.Thread(
            target=self._discovery_listener, daemon=True
        )
        self._discovery_thread.start()
        self._announce_thread = threading.Thread(
            target=self._server_broadcaster, daemon=True
        )
        self._announce_thread.start()
        logger.info("Cluster manager started - listener UDP:%d, announcer UDP:%d", DISCOVERY_PORT, SERVER_ANNOUNCE_PORT)

    @property
    def enabled(self) -> bool:
        return self._running

    def stop(self):
        self._running = False

    def _discovery_listener(self):
        """Listen for worker announcements via UDP broadcast."""
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            # Enable SO_REUSEPORT on macOS to allow multiple processes
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except (AttributeError, OSError):
                pass
            # Enable receiving broadcast packets
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.bind(("", DISCOVERY_PORT))
            sock.settimeout(2.0)

            logger.info(f" Discovery listener active on 0.0.0.0:{DISCOVERY_PORT}")

            while self._running:
                try:
                    data, addr = sock.recvfrom(8192)
                    ip = addr[0]

                    if data.startswith(DISCOVERY_MAGIC):
                        interfaces = self._ipv4_interfaces()
                        if any(ip == str(interface.ip) for interface in interfaces):
                            continue
                        payload_str = data[len(DISCOVERY_MAGIC):].decode("utf-8")
                        payload = json.loads(payload_str)
                        port = payload.get("port", WORKER_API_PORT)
                        if not self._is_worker_endpoint(ip, port, interfaces):
                            continue

                        if payload.get("transport") != "https":
                            continue

                        key = f"{ip}:{port}"
                        with self._lock:
                            if key not in self._workers:
                                self._workers[key] = WorkerInfo(ip, port)
                                logger.info(" Discovered HTTPS worker at %s:%d", ip, port)

                except socket.timeout:
                    # Check for stale workers every timeout cycle
                    self._expire_stale_workers()
                    continue
                except Exception as e:
                    logger.debug(f"Discovery parse error: {e}")

        except Exception as e:
            logger.error(f"Discovery listener failed: {e}", exc_info=True)
        finally:
            try:
                sock.close()
            except Exception:
                pass

    def _server_broadcaster(self):
        """Broadcast server presence on UDP so workers can find us and auto-register."""
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except (AttributeError, OSError):
                pass

            logger.info("Server announcer broadcasting on UDP:%d", SERVER_ANNOUNCE_PORT)

            while self._running:
                try:
                    for interface in self._ipv4_interfaces():
                        if interface.ip.is_loopback or interface.network.prefixlen >= 31:
                            continue
                        local_ip = str(interface.ip)
                        payload = json.dumps({
                            "ip": local_ip,
                            "port": 8000,
                            "name": "AudioEnhancerMAX",
                        }).encode("utf-8")
                        broadcast = str(interface.network.broadcast_address)
                        sock.sendto(SERVER_MAGIC + payload, (broadcast, SERVER_ANNOUNCE_PORT))
                except Exception as e:
                    logger.debug(f"Server announce failed: {e}")

                time.sleep(3)

        except Exception as e:
            logger.error(f"Server broadcaster failed: {e}")
        finally:
            try:
                sock.close()
            except Exception:
                pass

    @staticmethod
    def _ipv4_interfaces() -> list[IPv4Interface]:
        interfaces = []
        for addresses in psutil.net_if_addrs().values():
            for address in addresses:
                if address.family == socket.AF_INET and address.netmask:
                    interfaces.append(IPv4Interface(f"{address.address}/{address.netmask}"))
        return interfaces

    @staticmethod
    def _is_worker_endpoint(ip: str, port: int, interfaces: list[IPv4Interface]) -> bool:
        if type(port) is not int or not 1 <= port <= 65535:
            return False
        try:
            address = IPv4Address(ip)
        except ValueError:
            return False
        if address.is_unspecified or address.is_multicast or address.is_reserved:
            return False
        return any(
            address in interface.network
            and (
                interface.network.prefixlen >= 31
                or address not in (interface.network.network_address, interface.network.broadcast_address)
            )
            for interface in interfaces
        )

    @staticmethod
    def _tls_context() -> ssl.SSLContext:
        configured = os.getenv("AEMAX_WORKER_CA_FILE")
        local_ca = DATA_DIR / "edge-worker-ca.pem"
        ca_file = Path(configured).expanduser() if configured else local_ca
        return ssl.create_default_context(cafile=str(ca_file) if configured or ca_file.exists() else None)

    async def _probe_worker(self, worker: WorkerInfo, client: httpx.AsyncClient) -> None:
        worker.last_probe = time.time()
        response = await client.get(f"{worker.url}/worker/health")
        response.raise_for_status()
        data = response.json()
        worker.name = str(data.get("name", f"Worker-{worker.ip}"))
        worker.device_model = str(data.get("device_model", "Unknown"))
        worker.cpu_cores = data.get("cpu_cores", 0)
        worker.ram_gb = data.get("ram_gb", 0.0)
        worker.available_filters = data.get("filters", [])
        worker.benchmark_score = data.get("benchmark", 0)
        worker.last_seen = time.time()
        if worker.status != "busy":
            worker.status = "online"

    async def add_worker(self, ip: str, port: int = WORKER_API_PORT) -> dict:
        """Verify and add a worker by IP address."""
        if not self._is_worker_endpoint(ip, port, self._ipv4_interfaces()):
            return {"status": "error", "message": "Use a worker IPv4 address on a connected local network and a valid port."}
        key = f"{ip}:{port}"
        worker = WorkerInfo(ip, port)

        try:
            async with httpx.AsyncClient(timeout=5, verify=self._tls_context(), trust_env=False) as client:
                await self._probe_worker(worker, client)
        except (httpx.HTTPError, OSError, ValueError, AttributeError) as error:
            logger.info(" HTTPS worker verification failed for %s:%d: %s", ip, port, error)
            return {"status": "error", "message": "Cannot verify the HTTPS worker. Check its address and the trusted worker CA."}

        with self._lock:
            self._workers[key] = worker
        return {"status": "ok", "worker": worker.to_dict()}

    async def remove_worker(self, ip: str, port: int = WORKER_API_PORT) -> dict:
        """Remove a worker from the cluster."""
        key = f"{ip}:{port}"
        with self._lock:
            if key in self._workers:
                del self._workers[key]
                return {"status": "ok", "message": f"Worker {key} removed"}
        return {"status": "error", "message": f"Worker {key} not found"}

    async def get_status(self) -> dict:
        """Get cluster status."""
        if self._running:
            now = time.time()
            due_workers = sorted(
                (worker for worker in self._worker_snapshot() if now - worker.last_probe >= 15),
                key=lambda worker: worker.last_probe,
            )
            await self._refresh_workers(due_workers[:8])
        workers = [worker.to_dict() for worker in self._worker_snapshot()]
        workers.extend(worker.to_dict() for worker in self._mobile_workers(time.time()))
        online = len(self.online_workers)

        # Get local machine IP for worker setup
        local_ip = self._get_local_ip() if self._running else "disabled"

        return {
            "enabled": self._running,
            "total_workers": len(workers),
            "online_workers": online,
            "workers": workers,
            "orchestrator_ip": local_ip,
            "discovery_port": DISCOVERY_PORT,
            "worker_api_port": WORKER_API_PORT,
        }

    def _get_local_ip(self) -> str:
        return next(
            (str(interface.ip) for interface in self._ipv4_interfaces() if not interface.ip.is_loopback),
            "unknown",
        )

    def _expire_stale_workers(self):
        """Mark workers as offline if not seen for 30+ seconds."""
        now = time.time()
        for w in self._worker_snapshot():
            if w.status == "online" and (now - w.last_seen) > 30:
                logger.info(f" Worker {w.name} ({w.ip}) went stale, marking offline")
                w.status = "offline"

    def can_distribute(self, options_dict: dict) -> bool:
        """Check if the current filter set can benefit from distribution."""
        return bool(self.distributable_filters(options_dict))

    def distributable_filters(self, options_dict: dict) -> set[str]:
        """Return requested filters implemented by every active worker."""
        return self._shared_filters(self._processing_workers(), options_dict)

    def _processing_workers(self) -> List[WorkerInfo]:
        workers = self.online_workers
        # Legacy workers and native phones use different Voice EQ kernels.
        # Use one group for an entire job. Preserve wider legacy coverage.
        return [worker for worker in workers if not worker.mobile_id] or workers

    @staticmethod
    def _shared_filters(workers: List[WorkerInfo], options_dict: dict) -> set[str]:
        if not workers:
            return set()
        common = set(OFFLOADABLE_FILTERS)
        for worker in workers:
            common.intersection_update(worker.available_filters)
        return {key for key in common if options_dict.get(key) is True}

    async def process_distributed(
        self,
        audio: np.ndarray,
        sr: int,
        filters: dict,
        progress_callback=None,
    ) -> np.ndarray:
        """
        Split audio into chunks, distribute to workers, reassemble.
        Only DSP filters are offloaded; ML filters run locally after.
        """
        workers = self._processing_workers()
        if not workers:
            raise RuntimeError("Edge workers went offline before dispatch")

        # Only offload offloadable filters
        supported = self._shared_filters(workers, filters)
        offload_filters = {key: True for key in supported}

        if not offload_filters:
            raise RuntimeError("Edge workers no longer support the requested filters")

        # Split audio into N+1 overlapping chunks (N workers + self).
        n_nodes = len(workers) + 1  # +1 for local processing
        crossfade_samples = int(sr * 0.05)  # 50ms crossfade overlap
        boundaries = np.linspace(0, len(audio), n_nodes + 1, dtype=int)
        ranges = [
            (
                max(0, int(boundaries[i]) - crossfade_samples),
                min(len(audio), int(boundaries[i + 1]) + crossfade_samples),
            )
            for i in range(n_nodes)
        ]
        chunks = [audio[start:end] for start, end in ranges]

        if progress_callback:
            await progress_callback(
                "cluster", 0.1,
                f" Distributing to {len(workers)} worker(s)..."
            )

        # Dispatch chunks to workers (last chunk processed locally)
        tasks = []
        for i, worker in enumerate(workers):
            if i < len(chunks) - 1:
                tasks.append(
                    self._send_chunk_to_worker(
                        worker, chunks[i], sr, offload_filters, i
                    )
                )

        # Process last chunk locally with the same lightweight implementation.
        from app.services.edge_worker import process_chunk
        if workers[0].mobile_id:
            from desktop.companion.dsp import voice_eq

            def process_chunk(chunk, sample_rate, _filters):
                return np.asarray(voice_eq(chunk, sample_rate), dtype=np.float32)
        local_task = asyncio.to_thread(process_chunk, chunks[-1], sr, offload_filters)

        # Gather remote results
        results = [None] * n_nodes
        if tasks:
            remote_results = await asyncio.gather(*tasks, return_exceptions=True)
            for i, result in enumerate(remote_results):
                if isinstance(result, Exception):
                    logger.warning(f"Worker {workers[i].name} failed: {result}, processing locally")
                    results[i] = await asyncio.to_thread(
                        process_chunk, chunks[i], sr, offload_filters
                    )
                else:
                    results[i] = result
                    workers[i].tasks_completed += 1

        results[-1] = await local_task

        if progress_callback:
            await progress_callback(
                "cluster", 0.3,
                f" Reassembling {n_nodes} chunks..."
            )

        # Weighted overlap-add preserves the exact original duration while
        # smoothing independently processed chunk boundaries.
        output = np.zeros(len(audio), dtype=np.float64)
        weights = np.zeros(len(audio), dtype=np.float64)
        for index, (chunk, (start, end)) in enumerate(zip(results, ranges)):
            values = np.asarray(chunk, dtype=np.float64)[: end - start]
            weight = np.ones(len(values), dtype=np.float64)
            if index > 0:
                overlap = min(crossfade_samples * 2, len(values))
                weight[:overlap] = np.linspace(0.0, 1.0, overlap, endpoint=False)
            if index < n_nodes - 1:
                overlap = min(crossfade_samples * 2, len(values))
                weight[-overlap:] *= np.linspace(1.0, 0.0, overlap, endpoint=False)
            output[start:start + len(values)] += values * weight
            weights[start:start + len(values)] += weight
        missing = weights <= np.finfo(float).eps
        weights[missing] = 1.0
        output[missing] = np.asarray(audio, dtype=np.float64)[missing]
        return (output / weights).astype(np.float32)

    async def _send_chunk_to_worker(
        self,
        worker: WorkerInfo,
        chunk: np.ndarray,
        sr: int,
        filters: dict,
        chunk_id: int,
    ) -> np.ndarray:
        """Send an audio chunk to a worker for processing."""
        if not worker.mobile_id and not self._is_worker_endpoint(worker.ip, worker.port, self._ipv4_interfaces()):
            raise ValueError("Worker is no longer on a connected local network")
        worker.status = "busy"
        worker.current_task = f"chunk-{chunk_id}"

        try:
            buf = io.BytesIO()
            sf.write(buf, chunk, sr, format="WAV", subtype="FLOAT")
            if worker.mobile_id:
                from desktop.companion.control import current
                gateway = current()
                if gateway is None or not gateway.worker_allowed() or set(filters) != {"auto_eq"}:
                    raise RuntimeError("Mobile Voice EQ worker is unavailable")
                data = await asyncio.to_thread(gateway.worker.dispatch, worker.mobile_id, buf.getvalue())
                result, rate = sf.read(io.BytesIO(data), dtype="float32")
                if rate != sr or result.shape != chunk.shape or not np.all(np.isfinite(result)):
                    raise RuntimeError("Mobile result does not match the source layout")
                worker.status = "online"
                return result
            start_time = time.monotonic()
            async with httpx.AsyncClient(timeout=120, verify=self._tls_context(), trust_env=False) as client:
                response = await client.post(
                    f"{worker.url}/worker/process",
                    files={"audio": ("chunk.wav", buf.getvalue(), "audio/wav")},
                    data={"filters": json.dumps(filters), "sr": str(sr)},
                )
                response.raise_for_status()
                result_audio, rate = sf.read(io.BytesIO(response.content), dtype="float32")
                if rate != sr or result_audio.shape != chunk.shape:
                    raise ValueError("Worker returned unexpected audio dimensions")
                elapsed = time.monotonic() - start_time
                worker.total_processing_seconds += elapsed
                worker.last_seen = time.time()
                worker.status = "online"
                logger.info(" Worker at %s processed chunk %d in %.1fs", worker.ip, chunk_id, elapsed)
                return result_audio
        finally:
            if worker.status == "busy":
                worker.status = "offline"
            worker.current_task = None

    @staticmethod
    def _reassemble_chunks(
        chunks: List[np.ndarray],
        chunk_size: int,
        crossfade: int,
    ) -> np.ndarray:
        """Reassemble chunks with crossfade to avoid click artifacts."""
        if len(chunks) == 1:
            return chunks[0]

        # Simple concatenation with crossfade blending
        result_parts = []
        for i, chunk in enumerate(chunks):
            if chunk is None:
                continue

            if i == 0:
                # First chunk: use all except crossfade tail
                result_parts.append(chunk[:chunk_size])
            elif i == len(chunks) - 1:
                # Last chunk: skip crossfade head
                if crossfade > 0 and len(chunk) > crossfade:
                    # Crossfade blend with previous chunk's tail
                    overlap_len = min(crossfade, len(chunk))
                    if result_parts:
                        prev_tail = chunks[i-1][-overlap_len:] if chunks[i-1] is not None else np.zeros(overlap_len)
                        curr_head = chunk[:overlap_len]
                        fade_out = np.linspace(1, 0, overlap_len)
                        fade_in = np.linspace(0, 1, overlap_len)
                        blended = prev_tail * fade_out + curr_head * fade_in
                        result_parts.append(blended)
                    result_parts.append(chunk[overlap_len:])
                else:
                    result_parts.append(chunk)
            else:
                # Middle chunks
                if crossfade > 0:
                    result_parts.append(chunk[crossfade:-crossfade])
                else:
                    result_parts.append(chunk)

        return np.concatenate(result_parts)

    async def _refresh_workers(self, workers: list[WorkerInfo]) -> None:
        if not workers:
            return
        now = time.time()
        for worker in workers:
            worker.last_probe = now
        try:
            context = self._tls_context()
        except (OSError, ValueError) as error:
            logger.warning(" Cannot load the worker trust store: %s", error)
            for worker in workers:
                worker.status = "offline"
            return

        interfaces = self._ipv4_interfaces()
        async with httpx.AsyncClient(timeout=3, verify=context, trust_env=False) as client:
            async def refresh(worker: WorkerInfo) -> None:
                if not self._is_worker_endpoint(worker.ip, worker.port, interfaces):
                    worker.status = "offline"
                    return
                try:
                    await self._probe_worker(worker, client)
                except (httpx.HTTPError, OSError, ValueError, AttributeError):
                    if worker.status != "busy":
                        worker.status = "offline"

            await asyncio.gather(*(refresh(worker) for worker in workers))

    async def health_check_all(self) -> None:
        """Refresh worker capabilities over certificate-verified HTTPS."""
        await self._refresh_workers(self._worker_snapshot())


# Global singleton
cluster_manager = ClusterManager()
