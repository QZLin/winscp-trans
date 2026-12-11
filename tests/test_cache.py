import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import requests

from scripts.update import download_file


def response(status=200, body=b"translation", headers=None):
    result = MagicMock()
    result.__enter__.return_value = result
    result.status_code = status
    result.headers = headers or {}
    result.iter_content.return_value = [body]
    if status >= 400:
        http_response = requests.Response()
        http_response.status_code = status
        result.raise_for_status.side_effect = requests.HTTPError(response=http_response)
    return result


class DownloadCacheTests(unittest.TestCase):
    url = "https://winscp.net/translations/dll/6.7.2/chs.zip"

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.cache = self.root / "cache"
        self.destination = self.root / "download.zip"
        self.get_patch = patch("scripts.update.requests.get")
        self.get = self.get_patch.start()
        self.addCleanup(self.get_patch.stop)

    def fetch(self, result):
        self.get.return_value = result
        download_file(self.url, self.destination, self.cache)

    def seed(self):
        self.fetch(response(headers={"ETag": '"old"', "Last-Modified": "Thu, 10 Dec 2026 10:42:33 GMT"}))

    def test_304_reuses_verified_body_and_prefers_etag(self):
        self.seed()
        self.destination.unlink()
        result = response(304)
        self.fetch(result)
        self.assertEqual(self.destination.read_bytes(), b"translation")
        headers = self.get.call_args.kwargs["headers"]
        self.assertEqual(headers["If-None-Match"], '"old"')
        self.assertNotIn("If-Modified-Since", headers)
        self.assertEqual(headers["Cache-Control"], "no-cache")
        result.iter_content.assert_not_called()

    def test_same_version_update_replaces_body_and_validator(self):
        self.seed()
        self.fetch(response(body=b"updated translation", headers={"ETag": '"new"'}))
        self.assertEqual(self.destination.read_bytes(), b"updated translation")
        metadata = json.loads(next(self.cache.glob("*.json")).read_text())
        self.assertEqual(metadata["sha256"], hashlib.sha256(b"updated translation").hexdigest())
        self.fetch(response(304))
        self.assertEqual(self.get.call_args.kwargs["headers"]["If-None-Match"], '"new"')
        self.assertEqual(self.destination.read_bytes(), b"updated translation")

    def test_last_modified_fallback(self):
        modified = "Thu, 10 Dec 2026 10:42:33 GMT"
        self.fetch(response(headers={"Last-Modified": modified}))
        self.fetch(response(304))
        self.assertEqual(self.get.call_args.kwargs["headers"]["If-Modified-Since"], modified)

    def test_no_validators_downloads_again(self):
        self.fetch(response())
        self.fetch(response(body=b"new"))
        self.assertEqual(self.get.call_args.kwargs["headers"], {"Cache-Control": "no-cache"})
        self.assertEqual(self.destination.read_bytes(), b"new")

    def test_corrupt_or_missing_cache_downloads_without_conditions(self):
        for damage in ("body", "missing", "metadata", "metadata_type", "url"):
            with self.subTest(damage=damage):
                self.seed()
                body = next(self.cache.glob("*.zip"))
                metadata_path = next(self.cache.glob("*.json"))
                if damage == "body":
                    body.write_bytes(b"corrupt")
                elif damage == "missing":
                    body.unlink()
                elif damage == "metadata":
                    metadata_path.write_text("invalid JSON")
                elif damage == "metadata_type":
                    metadata_path.write_text("[]")
                else:
                    metadata = json.loads(metadata_path.read_text())
                    metadata["url"] = "https://example.org/other.zip"
                    metadata_path.write_text(json.dumps(metadata))
                self.fetch(response(body=b"fresh"))
                self.assertEqual(self.get.call_args.kwargs["headers"], {"Cache-Control": "no-cache"})
                self.assertEqual(self.destination.read_bytes(), b"fresh")

    def test_missing_package_does_not_use_stale_cache(self):
        self.seed()
        for status in (404, 410, 500):
            with self.subTest(status=status):
                self.destination.unlink(missing_ok=True)
                with self.assertRaises(requests.HTTPError):
                    self.fetch(response(status))
                self.assertFalse(self.destination.exists())

    def test_unexpected_304_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unexpected HTTP 304"):
            self.fetch(response(304))
        self.assertFalse(self.destination.exists())


if __name__ == "__main__":
    unittest.main()
