import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from transcriptforge.chatgpt_auth import ChatGPTAuthStore


class ChatGPTAuthStoreTests(unittest.TestCase):
    def test_dpapi_protect_returns_opaque_blob_without_indexing_it(self):
        encrypted = b"opaque-encrypted-credential"
        mock_win32crypt = SimpleNamespace(CryptProtectData=lambda *_args: encrypted)

        with patch.dict("sys.modules", {"win32crypt": mock_win32crypt}):
            protected = ChatGPTAuthStore._protect(b"credential-json")

        self.assertEqual(protected, encrypted)

    def test_host_id_is_created_and_reused(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ChatGPTAuthStore(Path(directory))
            first = store.host_id()
            second = ChatGPTAuthStore(Path(directory)).host_id()

            self.assertTrue(first.startswith("urn:uuid:"))
            self.assertEqual(first, second)
            self.assertTrue((Path(directory) / "chatgpt-host-id.txt").is_file())

    def test_missing_credentials_are_empty(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertIsNone(ChatGPTAuthStore(Path(directory)).load())


if __name__ == "__main__":
    unittest.main()
