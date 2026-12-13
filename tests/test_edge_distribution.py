import asyncio
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from ipaddress import IPv4Interface
from pathlib import Path
from unittest.mock import patch

import numpy as np

from app.services.cluster_manager import ClusterManager, OFFLOADABLE_FILTERS, WorkerInfo
from app.services.edge_worker import AVAILABLE_FILTERS, process_chunk


class EdgeDistributionTests(unittest.IsolatedAsyncioTestCase):
    def test_worker_advertises_only_implemented_filters(self):
        self.assertEqual(set(AVAILABLE_FILTERS), OFFLOADABLE_FILTERS)
        self.assertNotIn("frequency_restoration", AVAILABLE_FILTERS)
        self.assertNotIn("normalize", AVAILABLE_FILTERS)

    def test_worker_endpoints_use_the_connected_subnet_and_a_valid_port(self):
        interfaces = [IPv4Interface("192.168.10.3/26")]
        valid = ClusterManager._is_worker_endpoint
        self.assertTrue(valid("192.168.10.18", 8877, interfaces))
        self.assertFalse(valid("192.168.10.66", 8877, interfaces))
        self.assertFalse(valid("192.168.10.63", 8877, interfaces))
        self.assertFalse(valid("192.168.10.18", 65536, interfaces))
        self.assertFalse(valid("worker.local", 8877, interfaces))

    async def test_all_chunks_are_processed_and_duration_is_preserved(self):
        manager = ClusterManager()
        worker = WorkerInfo("127.0.0.2")
        worker.status = "online"
        worker.last_seen = time.time()
        worker.available_filters = list(AVAILABLE_FILTERS)
        manager._workers["127.0.0.2:8877"] = worker

        async def local_remote(_worker, chunk, sr, filters, _chunk_id):
            return process_chunk(chunk, sr, filters)

        manager._send_chunk_to_worker = local_remote
        audio = np.linspace(-0.2, 0.2, 32000, dtype=np.float32)
        result = await manager.process_distributed(
            audio, 16000, {"auto_eq": True}
        )

        self.assertEqual(len(result), len(audio))
        self.assertTrue(np.all(np.isfinite(result)))
        self.assertGreater(float(np.max(np.abs(result - audio))), 1e-6)

    def test_unimplemented_filter_is_never_distributed(self):
        manager = ClusterManager()
        worker = WorkerInfo("127.0.0.2")
        worker.status = "online"
        worker.last_seen = time.time()
        worker.available_filters = list(AVAILABLE_FILTERS)
        manager._workers["127.0.0.2:8877"] = worker
        self.assertFalse(manager.can_distribute({"frequency_restoration": True}))


class EdgeWorkerHttpsTests(unittest.IsolatedAsyncioTestCase):
    async def test_verified_https_offloads_audio_and_rejects_an_untrusted_certificate(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            certificate = directory / "worker.pem"
            key = directory / "worker.key"
            subprocess.run([
                "openssl", "req", "-x509", "-newkey", "ec",
                "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "1",
                "-subj", "/CN=AudioEnhancerMAX test worker",
                "-addext", "subjectAltName=IP:127.0.0.1",
                "-keyout", str(key), "-out", str(certificate),
            ], check=True, capture_output=True, timeout=15)

            with socket.socket() as reservation:
                reservation.bind(("127.0.0.1", 0))
                port = reservation.getsockname()[1]
            with (directory / "worker.log").open("w+") as log:
                with subprocess.Popen([
                    sys.executable, "-m", "app.services.edge_worker", "--port", str(port),
                    "--tls-cert", str(certificate), "--tls-key", str(key),
                ], stdout=log, stderr=subprocess.STDOUT) as worker_process:
                    try:
                        await self.exercise_worker(port, certificate)
                    except Exception:
                        log.seek(0)
                        print(log.read())
                        raise
                    finally:
                        worker_process.terminate()
                        worker_process.wait(timeout=5)

    async def exercise_worker(self, port: int, certificate: Path) -> None:
        manager = ClusterManager()
        with patch.dict(os.environ, {"AEMAX_WORKER_CA_FILE": str(certificate)}):
            for _ in range(50):
                response = await manager.add_worker("127.0.0.1", port)
                if response["status"] == "ok":
                    break
                await asyncio.sleep(0.1)
            else:
                self.fail(response["message"])

            await manager.health_check_all()
            self.assertEqual(len(manager.online_workers), 1)
            self.assertIn("auto_eq", manager.online_workers[0].available_filters)
            sample_rate = 16000
            audio = (0.1 * np.sin(2 * np.pi * 440 * np.arange(sample_rate) / sample_rate)).astype(np.float32)
            processed = await manager.process_distributed(audio, sample_rate, {"auto_eq": True})
            self.assertEqual(processed.shape, audio.shape)
            self.assertTrue(np.all(np.isfinite(processed)))
            self.assertEqual(manager.online_workers[0].tasks_completed, 1)

        worker = manager.online_workers[0]
        untrusted = ClusterManager()
        with patch.dict(os.environ, {"AEMAX_WORKER_CA_FILE": ""}):
            with patch("app.services.cluster_manager.DATA_DIR", certificate.parent):
                rejected = await untrusted.add_worker("127.0.0.1", port)
                fallback = await manager.process_distributed(audio, sample_rate, {"auto_eq": True})
        self.assertEqual(rejected["status"], "error")
        self.assertEqual(untrusted.worker_count, 0)
        self.assertEqual(worker.tasks_completed, 1)
        self.assertEqual(manager.online_workers, [])
        self.assertEqual(fallback.shape, audio.shape)
        self.assertTrue(np.all(np.isfinite(fallback)))


if __name__ == "__main__":
    unittest.main()
