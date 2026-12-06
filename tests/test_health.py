import asyncio
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.main import get_roadmap_votes, health, vote_feature


class HealthEndpointTests(unittest.TestCase):
    def test_health_works_without_optional_torch(self):
        with patch.dict(sys.modules, {"torch": None}):
            payload = asyncio.run(health())

        self.assertEqual(payload["status"], "healthy")
        self.assertEqual(payload["version"], "3.9.0")
        self.assertEqual(payload["release_channel"], "stable")
        self.assertEqual(payload["release_label"], "Stable")
        self.assertIn("build", payload)
        self.assertFalse(payload["mps_available"])


class RoadmapVoteTests(unittest.TestCase):
    def test_concurrent_votes_preserve_existing_counts(self):
        with TemporaryDirectory() as temporary:
            votes_file = Path(temporary) / "roadmap_votes.json"
            votes_file.write_text('{"existing": 8}', encoding="utf-8")
            with patch("app.main.ROADMAP_VOTES_FILE", votes_file):
                with ThreadPoolExecutor(max_workers=8) as executor:
                    updates = list(executor.map(vote_feature, [{"feature_id": "feature"}] * 24))
                self.assertEqual(get_roadmap_votes(), {"existing": 8, "feature": 24})
            self.assertEqual(sorted(update["votes"] for update in updates), list(range(1, 25)))


if __name__ == "__main__":
    unittest.main()
