import hashlib
import http.client
import io
import json
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from shared_file_service import (
    LOOPBACK_HOST,
    MAX_FILE_SIZE,
    SharedFileService,
    create_server,
    main,
)

PNG_DATA = b"\x89PNG\r\n\x1a\n" + b"image-data"
JPEG_DATA = b"\xff\xd8\xff\xe0" + b"image-data"


class SharedFileServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name) / "shared"
        self.service = SharedFileService(self.root)
        self.service.initialize()

    def write_incoming(self, relative_path: str, data: bytes) -> Path:
        path = self.service.incoming / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def test_initialize_creates_directory_layout(self) -> None:
        self.assertTrue(self.service.incoming.is_dir())
        self.assertTrue(self.service.accepted.is_dir())
        self.assertTrue(self.service.rejected.is_dir())

    def test_part_files_are_ignored(self) -> None:
        source = self.write_incoming("report.json.part", b'{"ok": true}')

        results = self.service.scan_once()

        self.assertEqual(results, [])
        self.assertTrue(source.exists())
        self.assertFalse((self.service.accepted / "report.json").exists())

    def test_valid_files_are_accepted_with_hashes(self) -> None:
        files = {
            "notes.txt": b"hello",
            "data.csv": b"name,value\nalpha,1\n",
            "data.json": b'{"ok": true}',
            "document.pdf": b"%PDF-1.4\ndocument",
            "image.png": PNG_DATA,
            "photo.jpg": JPEG_DATA,
            "photo.jpeg": JPEG_DATA,
        }
        for name, data in files.items():
            self.write_incoming(name, data)

        results = self.service.scan_once()

        self.assertEqual(len(results), len(files))
        self.assertTrue(all(result.status == "accepted" for result in results))
        for result in results:
            with self.subTest(file=result.relative_path):
                self.assertIsNotNone(result.sha256)
                self.assertEqual(len(result.sha256), 64)
                self.assertTrue((self.root / result.destination).is_file())
                self.assertFalse((self.service.incoming / result.relative_path).exists())

    def test_invalid_files_are_rejected(self) -> None:
        files = {
            "payload.exe": b"MZ",
            "broken.json": b"{",
            "fake.png": b"not a png",
            "invalid.txt": b"\xff\xfe",
            "empty.csv": b"",
            "fake.pdf": b"not a pdf",
        }
        for name, data in files.items():
            self.write_incoming(name, data)

        results = self.service.scan_once()

        self.assertEqual(len(results), len(files))
        self.assertTrue(all(result.status == "rejected" for result in results))
        for result in results:
            with self.subTest(file=result.relative_path):
                self.assertTrue((self.root / result.destination).is_file())
        self.assertEqual(list(self.service.accepted.iterdir()), [])

    def test_oversize_file_is_rejected(self) -> None:
        source = self.service.incoming / "large.txt"
        with source.open("wb") as file:
            file.truncate(MAX_FILE_SIZE + 1)

        results = self.service.scan_once()

        self.assertEqual(results[0].status, "rejected")
        self.assertIn("exceeds", results[0].reason)
        self.assertFalse(source.exists())

    def test_duplicate_accepted_name_is_not_overwritten(self) -> None:
        self.write_incoming("data.json", b'{"version": 1}')
        first = self.service.scan_once()[0]
        self.write_incoming("data.json", b'{"version": 2}')

        second = self.service.scan_once()[0]

        self.assertEqual(first.status, "accepted")
        self.assertEqual(second.status, "rejected")
        self.assertIn("Duplicate filename", second.reason)
        self.assertEqual(
            (self.service.accepted / "data.json").read_bytes(),
            b'{"version": 1}',
        )
        self.assertEqual(
            (self.root / second.destination).read_bytes(),
            b'{"version": 2}',
        )

    def test_rejected_duplicates_do_not_overwrite(self) -> None:
        self.write_incoming("broken.json", b"{")
        self.service.scan_once()
        self.write_incoming("broken.json", b"[")

        self.service.scan_once()

        rejected_files = list(self.service.rejected.iterdir())
        self.assertEqual(len(rejected_files), 2)
        self.assertEqual(
            {path.read_bytes() for path in rejected_files},
            {b"{", b"["},
        )

    def test_nested_files_keep_relative_paths(self) -> None:
        self.write_incoming("nested/data.json", b'{"ok": true}')

        result = self.service.scan_once()[0]

        self.assertEqual(result.status, "accepted")
        self.assertEqual(result.destination, "accepted/nested/data.json")
        accepted = self.service.read_accepted("nested/data.json")
        self.assertEqual(accepted.data, b'{"ok": true}')

    def test_symbolic_links_are_rejected(self) -> None:
        target = self.root / "target.txt"
        target.write_bytes(b"target")
        link = self.service.incoming / "link.txt"
        try:
            link.symlink_to(target)
        except OSError as error:
            self.skipTest(f"Symlinks are unavailable: {error}")

        result = self.service.scan_once()[0]

        self.assertEqual(result.status, "rejected")
        self.assertIn("Symbolic links", result.reason)
        self.assertEqual(target.read_bytes(), b"target")

    def test_read_accepted_rejects_traversal_and_symlinks(self) -> None:
        secret = self.root / "secret.txt"
        secret.write_bytes(b"secret")
        accepted = self.service.accepted / "public.txt"
        accepted.write_bytes(b"public")
        link = self.service.accepted / "link.txt"
        try:
            link.symlink_to(secret)
        except OSError as error:
            self.skipTest(f"Symlinks are unavailable: {error}")

        self.assertEqual(self.service.read_accepted("public.txt").data, b"public")
        with self.assertRaises(ValueError):
            self.service.read_accepted("../secret.txt")
        with self.assertRaises(ValueError):
            self.service.read_accepted(str(secret))
        with self.assertRaises(FileNotFoundError):
            self.service.read_accepted("link.txt")

    def test_cli_once_outputs_json_results(self) -> None:
        self.write_incoming("data.json", b'{"ok": true}')
        output = io.StringIO()

        with redirect_stdout(output):
            exit_code = main([str(self.root), "--once"])

        self.assertEqual(exit_code, 0)
        result = json.loads(output.getvalue())
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(result["relative_path"], "data.json")


class SharedFileAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name) / "shared"
        self.service = SharedFileService(self.root)
        self.service.initialize()
        (self.service.accepted / "hello.txt").write_bytes(b"hello")
        (self.root / "secret.txt").write_bytes(b"secret")
        self.server = create_server(self.service, 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)
        self.port = self.server.server_address[1]

    def stop_server(self) -> None:
        self.server.shutdown()
        self.thread.join(timeout=2)
        self.server.server_close()

    def request(self, method: str, path: str) -> tuple[int, dict[str, str], bytes]:
        connection = http.client.HTTPConnection(LOOPBACK_HOST, self.port, timeout=2)
        connection.request(method, path)
        response = connection.getresponse()
        body = response.read()
        headers = {name.lower(): value for name, value in response.getheaders()}
        status = response.status
        connection.close()
        return status, headers, body

    def test_server_binds_only_to_loopback(self) -> None:
        self.assertEqual(self.server.server_address[0], LOOPBACK_HOST)

    def test_get_file_returns_content_and_security_headers(self) -> None:
        status, headers, body = self.request("GET", "/files/hello.txt")

        self.assertEqual(status, 200)
        self.assertEqual(body, b"hello")
        self.assertEqual(headers["content-type"], "text/plain; charset=utf-8")
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertEqual(
            headers["x-content-sha256"],
            hashlib.sha256(b"hello").hexdigest(),
        )

    def test_missing_file_returns_404(self) -> None:
        status, _, body = self.request("GET", "/files/missing.txt")

        self.assertEqual(status, 404)
        self.assertEqual(json.loads(body)["error"], "File not found.")

    def test_traversal_returns_400(self) -> None:
        status, _, _ = self.request("GET", "/files/%2E%2E/secret.txt")

        self.assertEqual(status, 400)

    def test_write_methods_are_not_allowed(self) -> None:
        for method in ("POST", "PUT", "DELETE"):
            with self.subTest(method=method):
                status, _, _ = self.request(method, "/files/hello.txt")
                self.assertEqual(status, 405)

    def test_health_endpoint(self) -> None:
        status, _, body = self.request("GET", "/health")

        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"status": "ok"})


if __name__ == "__main__":
    unittest.main()
