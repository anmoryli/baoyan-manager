"""run_local.py: local CA / server certificate and HTTPS serving."""

from __future__ import annotations

import ipaddress
import json
import socket
import ssl
import stat
import threading
import urllib.error
import urllib.request
from pathlib import Path

from conftest import make_env
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import padding

from app import create_app
from run_local import CA_CERT_NAME, build_https_servers, ensure_tls_material


def _load(path: Path):
    from cryptography import x509

    return x509.load_pem_x509_certificate(path.read_bytes())


def test_tls_material_is_created_reused_and_renewable(tmp_path):
    instance = tmp_path / "instance"
    cert_path, key_path = ensure_tls_material(instance)
    ca_path = instance / CA_CERT_NAME

    assert cert_path == instance / "local-server.pem"
    assert key_path == instance / "local-server.key"
    assert ca_path.is_file()
    assert stat.S_IMODE(key_path.stat().st_mode) == 0o600
    assert stat.S_IMODE((instance / "local-ca.key").stat().st_mode) == 0o600

    leaf = _load(cert_path)
    ca = _load(ca_path)
    assert leaf.issuer == ca.subject
    assert ca.extensions.get_extension_for_class(x509.BasicConstraints).value.ca

    ca.public_key().verify(
        leaf.signature, leaf.tbs_certificate_bytes, padding.PKCS1v15(), leaf.signature_hash_algorithm
    )

    san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert "localhost" in san.get_values_for_type(x509.DNSName)
    assert ipaddress.ip_address("127.0.0.1") in san.get_values_for_type(x509.IPAddress)

    # A second call reuses the existing material.
    before = (cert_path.read_bytes(), ca_path.read_bytes())
    assert ensure_tls_material(instance) == (cert_path, key_path)
    assert (cert_path.read_bytes(), ca_path.read_bytes()) == before

    # Forcing a renewal replaces it with a new CA.
    ensure_tls_material(instance, force=True)
    assert ca_path.read_bytes() != before[1]


def test_run_local_serves_https_with_the_local_ca(tmp_path):
    from conftest import ENROLL_KEY

    app = create_app(env=make_env(tmp_path))
    instance = Path(app.config["OPS_INSTANCE_DIR"])
    cert, key = ensure_tls_material(instance)
    proxy, http_server = build_https_servers(app, "127.0.0.1", 0, cert, key, threads=4)
    port = proxy.server_address[1]
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    threading.Thread(target=http_server.run, daemon=True).start()

    context = ssl.create_default_context(cafile=str(instance / CA_CERT_NAME))
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=context))

    def get(path: str, host: str = "127.0.0.1"):
        with opener.open(f"https://{host}:{port}{path}", timeout=10) as response:
            return response.status, json.load(response)

    try:
        for host in ("localhost", "127.0.0.1"):
            assert get("/healthz", host) == (200, {"ok": True})
        assert get("/api/v1/ping")[1]["api_version"] == "1"

        # A stalled client must not block other connections.
        stalled = socket.create_connection(("127.0.0.1", port), timeout=5)
        try:
            assert get("/healthz")[0] == 200
        finally:
            stalled.close()

        # Large request bodies pass through the proxy intact.
        def post(path: str, payload: dict):
            request = urllib.request.Request(
                f"https://127.0.0.1:{port}{path}",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with opener.open(request, timeout=20) as response:
                    return response.status, json.load(response)
            except urllib.error.HTTPError as exc:
                return exc.code, json.load(exc)

        enroll_body = {"enroll_key": ENROLL_KEY, "client_id": "a" * 32, "app_version": "1.0.0"}
        status, body = post("/api/v1/enroll", {**enroll_body, "padding": "x" * 300_000})
        assert (status, body) == (400, {"error": "unknown_fields", "fields": ["padding"]})
        status, body = post("/api/v1/enroll", {**enroll_body, "padding": "x" * 600_000})
        assert (status, body) == (413, {"error": "payload_too_large"})
        status, body = post("/api/v1/enroll", enroll_body)
        assert status == 200
        assert body["user_id"].startswith("u_")

        # The system trust store must NOT accept the local CA.
        with socket.create_connection(("127.0.0.1", port), timeout=5):
            try:
                urllib.request.urlopen(f"https://127.0.0.1:{port}/healthz", timeout=10)
            except urllib.error.URLError as exc:
                assert isinstance(exc.reason, ssl.SSLCertVerificationError)
            else:  # pragma: no cover - would mean the certificate is publicly trusted
                raise AssertionError("local certificate unexpectedly verified against system CAs")
    finally:
        # The waitress loop keeps polling in its daemon thread until the test
        # process exits; closing its socket underneath select() would race.
        proxy.shutdown()
        proxy.server_close()
