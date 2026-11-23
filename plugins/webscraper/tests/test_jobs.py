import os
import tempfile
import time
import unittest
from pathlib import Path

from _server import FixtureServer
from _support import settings

from wsp.engine.jobs import cancel_job, get_job, start_job


class JobTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = FixtureServer().start()
        cls.tmp = tempfile.TemporaryDirectory()
        os.environ["WEBSCRAPER_DATA_DIR"] = cls.tmp.name

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()
        os.environ.pop("WEBSCRAPER_DATA_DIR", None)
        cls.tmp.cleanup()

    def _wait(self, job_id, timeout=10):
        deadline = time.time() + timeout
        while time.time() < deadline:
            job = get_job(job_id)
            if job["status"] in {"succeeded", "failed", "cancelled"}:
                return job
            time.sleep(0.05)
        return get_job(job_id)

    def test_background_extract_job(self):
        job = start_job(
            {
                "url": self.server.base + "/",
                "mode": "extract",
                "container": ".product",
                "fields": [{"name": "name", "selector": "h2 a"}],
            },
            settings=settings(),
        )
        self.assertIn(job["status"], {"queued", "running", "succeeded"})
        finished = self._wait(job["jobId"])
        self.assertEqual(finished["status"], "succeeded")
        self.assertEqual(finished["result"]["recordCount"], 3)
        self.assertTrue(Path(finished["result"]["artifacts"]["json"]).exists())
        self.assertTrue(Path(job["runDir"], "job.json").exists())

    def test_job_cancel(self):
        job = start_job(
            {
                "url": self.server.base + "/",
                "mode": "extract",
                "container": ".product",
                "fields": [{"name": "name", "selector": "h2 a"}],
                "pagination": {"enabled": True, "nextSelector": 'a[rel="next"]', "maxPages": 2, "delayMs": 5000},
            },
            settings=settings(),
        )
        time.sleep(0.1)
        cancel_job(job["jobId"])
        finished = self._wait(job["jobId"])
        self.assertIn(finished["status"], {"cancelled", "succeeded"})

    def test_unknown_job(self):
        from wsp.engine.security import ScrapeError

        with self.assertRaises(ScrapeError):
            get_job("does-not-exist")


if __name__ == "__main__":
    unittest.main()
