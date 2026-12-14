#!/usr/bin/env python3
"""Run the operations backend locally for integration testing.

Default (HTTPS)::

    .venv/bin/python run_local.py

serves https://127.0.0.1:8443 with a certificate issued by a local CA that is
generated on first run.  The CA certificate the desktop client should trust is
``instance/local-ca.pem``.

Plain HTTP (no TLS, e.g. for quick checks)::

    .venv/bin/python run_local.py --http        # http://127.0.0.1:8080

Environment variables are read from ``.env`` next to this file (existing
environment variables win).
"""

from __future__ import annotations

import argparse
import datetime as dt
import ipaddress
import select
import socket
import socketserver
import ssl
import sys
import threading
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app import create_app  # noqa: E402
from app.config import load_dotenv  # noqa: E402

CA_CERT_NAME = "local-ca.pem"
CA_KEY_NAME = "local-ca.key"
SERVER_CERT_NAME = "local-server.pem"
SERVER_KEY_NAME = "local-server.key"
RENEW_BEFORE_DAYS = 30
BACKLOG = 128
BUFFER_SIZE = 65536


# -- certificate material ---------------------------------------------------
def _key_pem(key) -> bytes:
    from cryptography.hazmat.primitives import serialization

    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    )


def _cert_pem(cert) -> bytes:
    from cryptography.hazmat.primitives import serialization

    return cert.public_bytes(serialization.Encoding.PEM)


def _write(path: Path, data: bytes, mode: int) -> None:
    path.write_bytes(data)
    path.chmod(mode)


def _still_usable(cert_path: Path, now: dt.datetime) -> bool:
    from cryptography import x509

    try:
        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    except Exception:  # noqa: BLE001 - any unreadable file means "regenerate"
        return False
    return cert.not_valid_after_utc > now + dt.timedelta(days=RENEW_BEFORE_DAYS)


def _generate_ca(now: dt.datetime):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "保研全流程管理 运营后台"),
            x509.NameAttribute(NameOID.COMMON_NAME, "BYQ Ops Local CA"),
        ]
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    return key, cert


def _generate_server(ca_key, ca_cert, now: dt.datetime):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "保研全流程管理 运营后台"),
            x509.NameAttribute(NameOID.COMMON_NAME, "localhost"),
        ]
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=825))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=True,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(
            x509.SubjectAlternativeName(
                [
                    x509.DNSName("localhost"),
                    x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
                    x509.IPAddress(ipaddress.ip_address("::1")),
                ]
            ),
            critical=False,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False
        )
        .sign(ca_key, hashes.SHA256())
    )
    return key, cert


def ensure_tls_material(instance_dir: Path, force: bool = False) -> tuple[Path, Path]:
    """Create (or reuse) the local CA and the server certificate.

    Returns ``(server_cert_path, server_key_path)``.  ``server_cert_path``
    contains the leaf certificate followed by the CA certificate.
    """
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization

    instance_dir.mkdir(parents=True, exist_ok=True)
    ca_cert_path = instance_dir / CA_CERT_NAME
    ca_key_path = instance_dir / CA_KEY_NAME
    server_cert_path = instance_dir / SERVER_CERT_NAME
    server_key_path = instance_dir / SERVER_KEY_NAME
    now = dt.datetime.now(dt.timezone.utc)

    ca_usable = ca_cert_path.is_file() and ca_key_path.is_file() and _still_usable(ca_cert_path, now)
    server_usable = (
        server_cert_path.is_file() and server_key_path.is_file() and _still_usable(server_cert_path, now)
    )
    if not force and ca_usable and server_usable:
        return server_cert_path, server_key_path

    if force or not ca_usable:
        ca_key, ca_cert = _generate_ca(now)
        _write(ca_key_path, _key_pem(ca_key), 0o600)
        _write(ca_cert_path, _cert_pem(ca_cert), 0o644)
        print(f"[byq-ops] 已生成本地 CA 证书: {ca_cert_path}", flush=True)
    else:
        ca_key = serialization.load_pem_private_key(ca_key_path.read_bytes(), password=None)
        ca_cert = x509.load_pem_x509_certificate(ca_cert_path.read_bytes())

    server_key, server_cert = _generate_server(ca_key, ca_cert, now)
    _write(server_key_path, _key_pem(server_key), 0o600)
    _write(server_cert_path, _cert_pem(server_cert) + _cert_pem(ca_cert), 0o644)
    print(f"[byq-ops] 已签发本地服务器证书: {server_cert_path}", flush=True)

    fingerprint = ca_cert.fingerprint(hashes.SHA256()).hex()
    print(
        "[byq-ops] CA SHA-256 指纹: "
        + ":".join(fingerprint[i : i + 2] for i in range(0, len(fingerprint), 2)).upper(),
        flush=True,
    )
    return server_cert_path, server_key_path


# -- serving ----------------------------------------------------------------
HANDSHAKE_TIMEOUT = 10
IDLE_TIMEOUT = 120


class _ProxyHandler(socketserver.BaseRequestHandler):
    """Terminate TLS, then pump bytes to the plain-HTTP waitress port.

    ``handle`` runs in its own thread per connection, so a slow or stalled
    handshake never blocks the accept loop or other clients.
    """

    def handle(self) -> None:
        plain: socket.socket = self.request
        try:
            plain.settimeout(HANDSHAKE_TIMEOUT)
            client = self.server.ssl_context.wrap_socket(plain, server_side=True)
        except (ssl.SSLError, OSError):
            return
        try:
            client.settimeout(None)
            self._pump(client)
        finally:
            try:
                client.close()
            except OSError:
                pass

    def _pump(self, client: socket.socket) -> None:
        try:
            backend = socket.create_connection(self.server.backend, timeout=5)
        except OSError:
            return
        backend.settimeout(None)
        watched = [client, backend]
        try:
            while watched:
                try:
                    readable, _, _ = select.select(watched, [], [], IDLE_TIMEOUT)
                except (OSError, ValueError):
                    return
                if not readable:
                    return  # idle for too long
                for source in readable:
                    target = backend if source is client else client
                    try:
                        data = source.recv(BUFFER_SIZE)
                    except (ssl.SSLError, OSError):
                        return
                    if not data:
                        watched.remove(source)
                        try:
                            target.shutdown(socket.SHUT_WR)
                        except OSError:
                            pass
                        continue
                    try:
                        target.sendall(data)
                    except (ssl.SSLError, OSError):
                        return
        finally:
            backend.close()


class TLSProxy(socketserver.ThreadingTCPServer):
    """Threaded TLS front-end: one thread per connection, blocking sockets.

    Waitress (3.x) has no TLS support of its own, and its async loop cannot
    cope with the ``SSLWantReadError`` / ``SSLWantWriteError`` that a
    non-blocking ``SSLSocket`` raises on partial records.  Terminating TLS in
    a small blocking proxy in front of a loopback-only waitress port keeps
    both sides simple and robust; the proxy is for local integration testing
    only – production TLS is terminated by Caddy (see docker-compose.yml).
    """

    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = BACKLOG

    def __init__(self, address: tuple[str, int], backend: tuple[str, int], ssl_context: ssl.SSLContext) -> None:
        super().__init__(address, _ProxyHandler)
        self.backend = backend
        self.ssl_context = ssl_context

    def handle_error(self, request, client_address) -> None:
        print(f"[byq-ops] 连接处理失败: {client_address}", flush=True)


def build_https_servers(app, host: str, port: int, cert: Path, key: Path, threads: int):
    """Return ``(tls_proxy, waitress_server)``; call ``serve_forever`` / ``run``."""
    from waitress import create_server

    http_server = create_server(app, host="127.0.0.1", port=0, threads=threads, url_scheme="https")

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(certfile=str(cert), keyfile=str(key))

    proxy = TLSProxy((host, port), ("127.0.0.1", http_server.effective_port), context)
    return proxy, http_server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="本地运行「保研全流程管理」运营后台")
    parser.add_argument("--http", action="store_true", help="使用 HTTP（默认端口 8080）而不是 HTTPS")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    parser.add_argument("--port", type=int, default=None, help="监听端口（默认 HTTPS 8443 / HTTP 8080）")
    parser.add_argument("--threads", type=int, default=4, help="waitress 工作线程数")
    parser.add_argument("--force-new-cert", action="store_true", help="强制重新生成本地 CA 与服务器证书")
    args = parser.parse_args(argv)

    load_dotenv(BASE_DIR / ".env")
    app = create_app()

    if args.http:
        from waitress import serve

        port = args.port or 8080
        print(f"[byq-ops] 管理后台: http://{args.host}:{port}/admin/login", flush=True)
        print(f"[byq-ops] API 根路径: http://{args.host}:{port}/api/v1/", flush=True)
        serve(app, host=args.host, port=port, threads=args.threads)
        return 0

    port = args.port or 8443
    instance_dir = Path(app.config["OPS_INSTANCE_DIR"])
    cert, key = ensure_tls_material(instance_dir, force=args.force_new_cert)
    proxy, http_server = build_https_servers(app, args.host, port, cert, key, args.threads)
    threading.Thread(target=proxy.serve_forever, name="byq-ops-tls", daemon=True).start()

    print(f"[byq-ops] 管理后台: https://{args.host}:{port}/admin/login", flush=True)
    print(f"[byq-ops] API 根路径: https://{args.host}:{port}/api/v1/", flush=True)
    print(f"[byq-ops] 客户端应信任的 CA 证书: {instance_dir / CA_CERT_NAME}", flush=True)
    try:
        http_server.run()
    except KeyboardInterrupt:
        pass
    finally:
        proxy.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
