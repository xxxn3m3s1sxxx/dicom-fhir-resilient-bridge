import socket

from src.fhir_server import FhirServer


def _read_http_response(conn: socket.socket) -> bytes:
    conn.settimeout(2)
    chunks = []
    while True:
        try:
            data = conn.recv(4096)
        except socket.timeout:
            break
        if not data:
            break
        chunks.append(data)
        if b"\r\n\r\n" in b"".join(chunks):
            # enough for our small OperationOutcome
            joined = b"".join(chunks)
            header, _, body = joined.partition(b"\r\n\r\n")
            if body:
                break
    return b"".join(chunks)


def test_server_rejects_oversized_content_length():
    server = FhirServer(port=0)
    server.start()
    port = server._server.server_address[1]
    conn = socket.create_connection(("127.0.0.1", port), timeout=2)
    try:
        body = b"{}"
        req = (
            b"POST /fhir/ImagingStudy HTTP/1.1\r\n"
            b"Host: localhost\r\n"
            b"Content-Type: application/fhir+json\r\n"
            b"Content-Length: 999999999\r\n"
            b"\r\n" + body
        )
        conn.sendall(req)
        resp = _read_http_response(conn)
    finally:
        conn.close()
        server.stop()

    assert b" 413 " in resp
    assert b"OperationOutcome" in resp
