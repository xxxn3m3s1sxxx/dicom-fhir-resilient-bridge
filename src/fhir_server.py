import json
import logging
import uuid
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler

MAX_REQUEST_BODY_BYTES = 10 * 1024 * 1024
from typing import Optional

logger = logging.getLogger("SABES_System_Architect")

_STORE: list = []
_SHUTDOWN_EVENT = threading.Event()


class _FhirHandler(BaseHTTPRequestHandler):
    server_version = "SABES-FHIR-Stub/1.0"
    base_url = "http://localhost:8899/fhir"

    def log_message(self, fmt, *args):
        logger.debug(f"FHIR server: {fmt % args}")

    def _respond(self, code: int, body: dict) -> None:
        payload = json.dumps(body, indent=2).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/fhir+json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _operation_outcome(self, code: int, diagnostics: str) -> dict:
        return {
            "resourceType": "OperationOutcome",
            "issue": [{
                "severity": "error",
                "code": "processing",
                "diagnostics": diagnostics
            }]
        }

    def do_POST(self):
        if "/ImagingStudy" not in self.path:
            self._respond(404, self._operation_outcome(
                404, f"Endpoint not found: {self.path}"))
            return

        raw_length = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            self._respond(400, self._operation_outcome(
                400, "Invalid Content-Length header"))
            return
        if length < 0:
            self._respond(400, self._operation_outcome(
                400, "Invalid Content-Length header"))
            return
        if length == 0:
            self._respond(400, self._operation_outcome(
                400, "Empty request body"))
            return
        if length > MAX_REQUEST_BODY_BYTES:
            self._respond(413, self._operation_outcome(
                413, "Request body too large"))
            return

        try:
            raw = self.rfile.read(length)
            resource = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            self._respond(400, self._operation_outcome(
                400, f"Invalid JSON: {e}"))
            return

        if not isinstance(resource, dict):
            self._respond(400, self._operation_outcome(
                400, "Request body must be a JSON object"))
            return

        if resource.get("resourceType") != "ImagingStudy":
            self._respond(400, self._operation_outcome(
                400, f"Expected ImagingStudy, got {resource.get('resourceType')}"))
            return

        resource_id = f"imaging-study-{uuid.uuid4().hex[:12]}"
        resource["id"] = resource_id
        resource["meta"] = resource.get("meta", {})
        resource["meta"]["versionId"] = "1"
        resource["meta"]["lastUpdated"] = (
            __import__("datetime").datetime
            .now(__import__("datetime").timezone.utc)
            .strftime("%Y-%m-%dT%H:%M:%SZ")
        )
        _STORE.append(resource)

        location = f"{self.base_url}/ImagingStudy/{resource_id}"
        self.send_response(201)
        self.send_header("Content-Type", "application/fhir+json")
        self.send_header("Location", location)
        payload = json.dumps(resource, indent=2).encode("utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)
        logger.info(f"FHIR server stored ImagingStudy/{resource_id}")

    def do_GET(self):
        if self.path == "/fhir" or self.path == "/fhir/":
            body = {
                "resourceType": "CapabilityStatement",
                "status": "active",
                "publisher": "SABES Demo",
                "kind": "instance",
                "version": "1.0.0",
                "fhirVersion": "4.0.1",
                "acceptUnknown": "no",
                "format": ["json"],
                "rest": [{
                    "mode": "server",
                    "resource": [{
                        "type": "ImagingStudy",
                        "interaction": [{"code": "create"}]
                    }]
                }]
            }
            self._respond(200, body)
        elif "/ImagingStudy" in self.path and len(_STORE) > 0:
            body = {
                "resourceType": "Bundle",
                "type": "searchset",
                "total": len(_STORE),
                "entry": [{"resource": r} for r in _STORE]
            }
            self._respond(200, body)
        else:
            self._respond(200, {
                "resourceType": "CapabilityStatement",
                "status": "active",
                "fhirVersion": "4.0.1"
            })


class FhirServer:
    def __init__(self, host: str = "localhost", port: int = 8899):
        self.host = host
        self.port = port
        self._server: Optional[HTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        self._server = HTTPServer((self.host, self.port), _FhirHandler)
        actual_port = self._server.server_address[1]
        self.port = actual_port
        _FhirHandler.base_url = f"http://{self.host}:{actual_port}/fhir"
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        logger.info(f"FHIR stub server running on {_FhirHandler.base_url}")

    def _run(self) -> None:
        with self._server:
            self._server.serve_forever(poll_interval=0.5)

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            logger.info("FHIR stub server stopped")

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}/fhir"

    @staticmethod
    def stored_resources() -> list:
        return list(_STORE)

    @staticmethod
    def clear() -> None:
        _STORE.clear()
