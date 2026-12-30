from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import logging
import os
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Sequence
from urllib.parse import unquote, urlsplit

LOOPBACK_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
MAX_FILE_SIZE = 20 * 1024 * 1024
CONTENT_TYPES = {
    ".txt": "text/plain; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".json": "application/json",
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


@dataclass(frozen=True)
class ValidationResult:
    accepted: bool
    reason: str
    size: int
    sha256: str | None = None


@dataclass(frozen=True)
class ProcessedFile:
    relative_path: str
    status: str
    reason: str
    size: int
    sha256: str | None
    destination: str | None

    def to_dict(self) -> dict[str, object]:
        return {
            "relative_path": self.relative_path,
            "status": self.status,
            "reason": self.reason,
            "size": self.size,
            "sha256": self.sha256,
            "destination": self.destination,
        }


@dataclass(frozen=True)
class AcceptedFile:
    data: bytes
    content_type: str
    sha256: str


def validate_file(path: Path) -> ValidationResult:
    size = path.stat().st_size
    extension = path.suffix.lower()
    if extension not in CONTENT_TYPES:
        return ValidationResult(
            False,
            f"File type '{extension or '(none)'}' is not allowed.",
            size,
        )
    if size == 0:
        return ValidationResult(False, "File is empty.", size)
    if size > MAX_FILE_SIZE:
        return ValidationResult(
            False,
            f"File exceeds the {MAX_FILE_SIZE}-byte limit.",
            size,
        )

    data = path.read_bytes()
    size = len(data)
    if size > MAX_FILE_SIZE:
        return ValidationResult(
            False,
            f"File exceeds the {MAX_FILE_SIZE}-byte limit.",
            size,
        )
    digest = hashlib.sha256(data).hexdigest()
    extension = path.suffix.lower()

    if extension in {".txt", ".csv", ".json"}:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return ValidationResult(
                False,
                "Text file is not valid UTF-8.",
                size,
                digest,
            )

        if extension == ".json":
            try:
                json.loads(text)
            except json.JSONDecodeError as error:
                return ValidationResult(
                    False,
                    f"Invalid JSON: {error.msg}.",
                    size,
                    digest,
                )
        elif extension == ".csv":
            try:
                rows = list(csv.reader(io.StringIO(text), strict=True))
            except csv.Error as error:
                return ValidationResult(
                    False,
                    f"Invalid CSV: {error}.",
                    size,
                    digest,
                )
            if not any(cell.strip() for row in rows for cell in row):
                return ValidationResult(
                    False,
                    "CSV contains no data.",
                    size,
                    digest,
                )
    elif extension == ".pdf" and not data.startswith(b"%PDF-"):
        return ValidationResult(False, "Invalid PDF header.", size, digest)
    elif extension == ".png" and not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ValidationResult(False, "Invalid PNG header.", size, digest)
    elif extension in {".jpg", ".jpeg"} and not data.startswith(b"\xff\xd8\xff"):
        return ValidationResult(False, "Invalid JPEG header.", size, digest)

    return ValidationResult(True, "OK", size, digest)


def unique_destination(root: Path, relative_path: Path) -> Path:
    candidate = root / relative_path
    counter = 1
    while candidate.exists() or candidate.is_symlink():
        name = f"{relative_path.stem}.{counter}{relative_path.suffix}"
        candidate = root / relative_path.with_name(name)
        counter += 1
    return candidate


class SharedFileService:
    def __init__(self, root: Path) -> None:
        self.root = root.expanduser().resolve()
        self.incoming = self.root / "incoming"
        self.accepted = self.root / "accepted"
        self.rejected = self.root / "rejected"

    def initialize(self) -> None:
        for directory in (self.root, self.incoming, self.accepted, self.rejected):
            directory.mkdir(parents=True, exist_ok=True)

    def _reject(
        self,
        source: Path,
        relative_path: Path,
        validation: ValidationResult,
        reason: str,
    ) -> ProcessedFile:
        destination = unique_destination(self.rejected, relative_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        source.rename(destination)
        return ProcessedFile(
            relative_path.as_posix(),
            "rejected",
            reason,
            validation.size,
            validation.sha256,
            destination.relative_to(self.root).as_posix(),
        )

    def process_file(self, source: Path) -> ProcessedFile | None:
        relative_path = source.relative_to(self.incoming)
        if source.name.lower().endswith(".part"):
            return None
        if source.is_symlink():
            validation = ValidationResult(False, "Symbolic link", 0)
            return self._reject(
                source,
                relative_path,
                validation,
                "Symbolic links are not accepted.",
            )
        if not source.is_file():
            return None

        try:
            validation = validate_file(source)
        except OSError as error:
            validation = ValidationResult(False, str(error), 0)

        if not validation.accepted:
            return self._reject(
                source,
                relative_path,
                validation,
                validation.reason,
            )

        destination = self.accepted / relative_path
        if destination.exists() or destination.is_symlink():
            return self._reject(
                source,
                relative_path,
                validation,
                "Duplicate filename; the accepted file was not overwritten.",
            )

        destination.parent.mkdir(parents=True, exist_ok=True)
        source.rename(destination)
        return ProcessedFile(
            relative_path.as_posix(),
            "accepted",
            "OK",
            validation.size,
            validation.sha256,
            destination.relative_to(self.root).as_posix(),
        )

    def scan_once(self) -> list[ProcessedFile]:
        self.initialize()
        results: list[ProcessedFile] = []
        for directory, directory_names, file_names in os.walk(
            self.incoming,
            followlinks=False,
        ):
            directory_names[:] = sorted(
                name
                for name in directory_names
                if not (Path(directory) / name).is_symlink()
            )
            for name in sorted(file_names):
                source = Path(directory) / name
                if name.lower().endswith(".part"):
                    continue
                try:
                    result = self.process_file(source)
                except OSError as error:
                    result = ProcessedFile(
                        source.relative_to(self.incoming).as_posix(),
                        "error",
                        str(error),
                        0,
                        None,
                        None,
                    )
                if result is not None:
                    results.append(result)
        return results

    def read_accepted(self, relative_path: str) -> AcceptedFile:
        relative = Path(relative_path)
        if (
            not relative.parts
            or relative.is_absolute()
            or any(part in {".", ".."} for part in relative.parts)
        ):
            raise ValueError("Invalid file path.")

        unresolved = self.accepted / relative
        if unresolved.is_symlink():
            raise FileNotFoundError("Accepted file not found.")
        root = self.accepted.resolve()
        candidate = unresolved.resolve()
        try:
            candidate.relative_to(root)
        except ValueError as error:
            raise ValueError("Invalid file path.") from error
        if not candidate.is_file():
            raise FileNotFoundError("Accepted file not found.")
        if candidate.stat().st_size > MAX_FILE_SIZE:
            raise ValueError("File exceeds the size limit.")

        data = candidate.read_bytes()
        return AcceptedFile(
            data=data,
            content_type=CONTENT_TYPES.get(
                candidate.suffix.lower(),
                "application/octet-stream",
            ),
            sha256=hashlib.sha256(data).hexdigest(),
        )


class SharedFileRequestHandler(BaseHTTPRequestHandler):
    server_version = "SharedFileService/1.0"
    sys_version = ""

    def _send_json(self, status: int, payload: dict[str, str]) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/health":
            self._send_json(200, {"status": "ok"})
            return
        if not path.startswith("/files/"):
            self._send_json(404, {"error": "Not found."})
            return

        relative_path = unquote(path[len("/files/") :])
        try:
            accepted = self.server.service.read_accepted(relative_path)
        except ValueError:
            self._send_json(400, {"error": "Invalid file path."})
            return
        except FileNotFoundError:
            self._send_json(404, {"error": "File not found."})
            return
        except OSError:
            self._send_json(500, {"error": "Could not read file."})
            return

        self.send_response(200)
        self.send_header("Content-Type", accepted.content_type)
        self.send_header("Content-Length", str(len(accepted.data)))
        self.send_header("X-Content-SHA256", accepted.sha256)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'")
        self.end_headers()
        self.wfile.write(accepted.data)

    def _read_only(self) -> None:
        self.close_connection = True
        self._send_json(405, {"error": "Method not allowed."})

    def do_POST(self) -> None:
        self._read_only()

    def do_PUT(self) -> None:
        self._read_only()

    def do_DELETE(self) -> None:
        self._read_only()

    def log_message(self, format: str, *args: object) -> None:
        logging.info("API " + format, *args)


class SharedFileHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], service: SharedFileService) -> None:
        self.service = service
        super().__init__(address, SharedFileRequestHandler)


def create_server(service: SharedFileService, port: int = DEFAULT_PORT) -> SharedFileHTTPServer:
    service.initialize()
    return SharedFileHTTPServer((LOOPBACK_HOST, port), service)


def run_service(service: SharedFileService, port: int, scan_interval: float) -> None:
    server = create_server(service, port)
    stop_event = threading.Event()

    def scan_loop() -> None:
        while not stop_event.is_set():
            try:
                for result in service.scan_once():
                    logging.info(
                        "%s %s: %s",
                        result.status.upper(),
                        result.relative_path,
                        result.reason,
                    )
            except Exception:
                logging.exception("File scan failed")
            stop_event.wait(scan_interval)

    scanner = threading.Thread(target=scan_loop, daemon=True)
    scanner.start()
    logging.info(
        "Read-only API listening on http://%s:%s",
        LOOPBACK_HOST,
        server.server_address[1],
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logging.info("Stopping service")
    finally:
        stop_event.set()
        server.server_close()
        scanner.join()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate shared-folder files and serve accepted files on loopback only."
    )
    parser.add_argument("root", type=Path, help="Shared-file service root directory")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Scan and validate current incoming files without starting the API",
    )
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Loopback API port")
    parser.add_argument(
        "--scan-interval",
        type=float,
        default=2.0,
        help="Seconds between incoming-folder scans",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    if args.scan_interval <= 0:
        parser.error("scan-interval must be greater than zero")

    service = SharedFileService(args.root)
    try:
        if args.once:
            for result in service.scan_once():
                print(json.dumps(result.to_dict(), ensure_ascii=False))
            return 0
        run_service(service, args.port, args.scan_interval)
    except OSError as error:
        parser.exit(1, f"error: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
