import sys
import json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.fhir_server import FhirServer


def _valid_resource():
    return {
        "resourceType": "ImagingStudy",
        "status": "available",
        "subject": {"reference": "Patient/TEST-001"},
        "series": [{"uid": "1.2.3", "modality": {"code": "MR"}}]
    }


def test_server_accepts_valid_imaging_study():
    server = FhirServer(port=0)
    server.start()
    server.clear()
    port = server._server.server_address[1]
    base_url = f"http://localhost:{port}/fhir"

    import requests
    resp = requests.post(
        f"{base_url}/ImagingStudy",
        json=_valid_resource(),
        headers={"Content-Type": "application/fhir+json"}
    )
    assert resp.status_code == 201
    assert resp.headers.get("Location", "").startswith(f"{base_url}/ImagingStudy/")
    body = resp.json()
    assert body["resourceType"] == "ImagingStudy"
    assert body["id"].startswith("imaging-study-")
    server.stop()


def test_server_stores_resource():
    server = FhirServer(port=0)
    server.start()
    server.clear()
    port = server._server.server_address[1]

    import requests
    resp = requests.post(
        f"http://localhost:{port}/fhir/ImagingStudy",
        json=_valid_resource(),
        headers={"Content-Type": "application/fhir+json"}
    )
    assert resp.status_code == 201
    stored = server.stored_resources()
    assert len(stored) == 1
    assert stored[0]["id"] == resp.json()["id"]
    server.stop()


def test_server_rejects_non_imaging_study():
    server = FhirServer(port=0)
    server.start()
    server.clear()
    port = server._server.server_address[1]

    import requests
    resp = requests.post(
        f"http://localhost:{port}/fhir/ImagingStudy",
        json={"resourceType": "Patient"},
        headers={"Content-Type": "application/fhir+json"}
    )
    assert resp.status_code == 400
    body = resp.json()
    assert body["resourceType"] == "OperationOutcome"
    server.stop()


def test_server_rejects_empty_body():
    server = FhirServer(port=0)
    server.start()
    port = server._server.server_address[1]

    import requests
    resp = requests.post(
        f"http://localhost:{port}/fhir/ImagingStudy",
        data=b"",
        headers={"Content-Type": "application/fhir+json"}
    )
    assert resp.status_code == 400
    server.stop()


def test_server_returns_capability_statement():
    server = FhirServer(port=0)
    server.start()
    port = server._server.server_address[1]

    import requests
    resp = requests.get(f"http://localhost:{port}/fhir")
    assert resp.status_code == 200
    body = resp.json()
    assert body["resourceType"] == "CapabilityStatement"
    assert body["fhirVersion"] == "4.0.1"
    server.stop()


def test_server_returns_bundle_on_get():
    server = FhirServer(port=0)
    server.start()
    server.clear()
    port = server._server.server_address[1]

    import requests
    requests.post(
        f"http://localhost:{port}/fhir/ImagingStudy",
        json=_valid_resource(),
        headers={"Content-Type": "application/fhir+json"}
    )
    resp = requests.get(f"http://localhost:{port}/fhir/ImagingStudy")
    assert resp.status_code == 200
    body = resp.json()
    assert body["resourceType"] == "Bundle"
    assert body["total"] == 1
    server.stop()

def test_server_rejects_invalid_content_length():
    server = FhirServer(port=0)
    server.start()
    port = server._server.server_address[1]

    import http.client
    conn = http.client.HTTPConnection("localhost", port, timeout=3)
    body = b'{"resourceType":"ImagingStudy"}'
    conn.putrequest("POST", "/fhir/ImagingStudy")
    conn.putheader("Content-Type", "application/fhir+json")
    conn.putheader("Content-Length", "abc")
    conn.endheaders()
    conn.send(body)
    resp = conn.getresponse()
    assert resp.status == 400
    payload = json.loads(resp.read())
    assert payload["resourceType"] == "OperationOutcome"
    conn.close()
    server.stop()

def test_server_rejects_non_object_json_body():
    server = FhirServer(port=0)
    server.start()
    port = server._server.server_address[1]

    import http.client
    conn = http.client.HTTPConnection("localhost", port, timeout=3)
    body = b"[]"
    conn.request(
        "POST",
        "/fhir/ImagingStudy",
        body=body,
        headers={
            "Content-Type": "application/fhir+json",
            "Content-Length": str(len(body)),
        },
    )
    resp = conn.getresponse()
    assert resp.status == 400
    payload = json.loads(resp.read())
    assert payload["resourceType"] == "OperationOutcome"
    conn.close()
    server.stop()
