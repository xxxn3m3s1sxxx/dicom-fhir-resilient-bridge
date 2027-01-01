import sys
import json
import threading
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.fhir_client import FhirClient


def _stub_handler(responder):
    from http.server import HTTPServer, BaseHTTPRequestHandler

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length)
            responder["body"] = json.loads(body)
            self.send_response(201)
            self.send_header("Content-Type", "application/fhir+json")
            self.send_header("Location", "/fhir/ImagingStudy/test-id")
            self.end_headers()
            self.wfile.write(b'{"resourceType":"ImagingStudy","id":"test-id"}')

        def log_message(self, fmt, *args):
            pass

    server = HTTPServer(("localhost", 0), Handler)
    responder["port"] = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    server._serve_thread = t
    return server


def test_fhir_client_sends_resource():
    responder = {}
    server = _stub_handler(responder)
    try:
        port = responder["port"]
        client = FhirClient(base_url=f"http://localhost:{port}/fhir", timeout=5)
        resource = {
            "resourceType": "ImagingStudy",
            "id": "test-123",
            "subject": {"reference": "Patient/TEST-001"},
            "series": [{"modality": {"code": "MR"}}]
        }
        result = client.send(resource)
        assert result is True
        assert responder["body"]["resourceType"] == "ImagingStudy"
    finally:
        server.shutdown()
        server.server_close()
        server._serve_thread.join(timeout=5)


def test_fhir_client_raises_on_rejection():
    from http.server import HTTPServer, BaseHTTPRequestHandler

    class RejectHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b'{"resourceType":"OperationOutcome"}')

        def log_message(self, fmt, *args):
            pass

    server = HTTPServer(("localhost", 0), RejectHandler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        client = FhirClient(base_url=f"http://localhost:{port}/fhir", timeout=5)
        resource = {"resourceType": "ImagingStudy"}
        try:
            client.send(resource)
            assert False, "Expected ConnectionError"
        except ConnectionError:
            pass
    finally:
        server.shutdown()
        server.server_close()
        t.join(timeout=5)


def test_fhir_client_raises_on_unreachable():
    client = FhirClient(base_url="http://localhost:1/fhir", timeout=1)
    try:
        client.send({"resourceType": "ImagingStudy"})
        assert False, "Expected ConnectionError"
    except ConnectionError:
        pass

def test_fhir_client_normalizes_invalid_url_to_connection_error():
    client = FhirClient(base_url="ftp://badhost:9999/fhir", timeout=1)
    try:
        client.send({"resourceType": "ImagingStudy"})
        assert False, "Expected ConnectionError"
    except ConnectionError:
        pass
