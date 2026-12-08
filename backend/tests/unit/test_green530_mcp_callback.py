"""Synthetic transport tests; no live MCP profile, network, or secrets."""

import datetime
import importlib.util
import ipaddress
import json
import ssl
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

pytestmark = pytest.mark.unit
URL = "https://127.0.0.1:18011"
URL_ENV = "AETHOS_GREEN530_BROKER_URL"
PIN_ENV = "AETHOS_GREEN530_BROKER_CERT_SHA256"


@pytest.fixture
def mcp(monkeypatch):
    class FixtureMCP:
        def tool(self):
            return lambda fn: fn

    path = Path(__file__).resolve().parents[3] / "integrations/hermes/aethos_mcp_server.py"
    spec = importlib.util.spec_from_file_location("fixture_mcp", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    # Only stub the optional MCP registrar; exercise the real outbound client code.
    with monkeypatch.context() as patch:
        patch.setattr(importlib, "import_module", lambda _: SimpleNamespace(FastMCP=lambda _: FixtureMCP()))
        spec.loader.exec_module(module)
    for key in (URL_ENV, PIN_ENV, "AETHOS_INTERNAL_API_URL", "AETHOS_TOOL_TIMEOUT_SECONDS"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("AETHOS_HERMES_TOOL_TOKEN", "fixture-tool-token")
    return module


def cert_pair(tmp_path, name, *, ca=False, ip="127.0.0.1"):
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.UTC)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(ip))]), False)
            .add_extension(x509.BasicConstraints(ca=ca, path_length=None), True)
            .sign(key, hashes.SHA256()))
    pem = tmp_path / f"{name}.pem"
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path = tmp_path / f"{name}.key"
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(pem, key_path)
    return pem, cert.fingerprint(hashes.SHA256()).hex(), server


@pytest.fixture
def green(mcp, tmp_path, monkeypatch):
    pem, pin, server = cert_pair(tmp_path, "green")
    monkeypatch.setattr(mcp, "_GREEN_CERT", pem, raising=False)
    monkeypatch.setattr(mcp, "_green530", True, raising=False)
    monkeypatch.setenv(URL_ENV, URL)
    monkeypatch.setenv(PIN_ENV, pin)
    return mcp, server


def tls_handshake(client_ctx, server_ctx):
    # Real OpenSSL handshake over memory buffers: no socket or listening port.
    ci, co, si, so = (ssl.MemoryBIO() for _ in range(4))
    client = client_ctx.wrap_bio(ci, co, server_hostname="127.0.0.1")
    server = server_ctx.wrap_bio(si, so, server_side=True)
    for _ in range(10):
        for peer, source, target in ((client, co, si), (server, so, ci)):
            try:
                peer.do_handshake()
            except ssl.SSLWantReadError:
                pass
            target.write(source.read())
        if client.version() and server.version():
            return
    pytest.fail("TLS fixture handshake did not complete")


@pytest.mark.parametrize("status", [200, 403, 307, 401])
async def test_green_private_post_preserves_broker_contract(green, monkeypatch, status):
    mcp, server = green
    original = httpx.AsyncClient
    seen = []

    def reply(request):
        seen.append(request.url)
        assert str(request.url) == URL + "/api/v1/atlas-tools/execute"
        assert request.headers["Authorization"] == "Bearer fixture-tool-token"
        assert json.loads(request.content) == {"context_ref": "ctx-fixture", "tool_name": "read", "arguments": {}}
        return httpx.Response(status, json={"result": {"green": True}}, headers={"Location": "http://127.0.0.1:8011"})

    def factory(**kwargs):
        assert kwargs["verify"].check_hostname and kwargs["verify"].verify_mode == ssl.CERT_REQUIRED
        assert kwargs["trust_env"] is False and kwargs["follow_redirects"] is False
        tls_handshake(kwargs["verify"], server)
        return original(transport=httpx.MockTransport(reply), **kwargs)

    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:8011")
    monkeypatch.setattr(mcp.httpx, "AsyncClient", factory)
    if status == 200:
        assert await mcp._execute("read", "ctx-fixture", {}) == {"green": True}
    elif status == 403:
        assert (await mcp._execute("read", "ctx-fixture", {}))["policy_denied"] is True
    else:
        with pytest.raises(RuntimeError, match=f"HTTP {status}"):
            await mcp._execute("read", "ctx-fixture", {})
    assert len(seen) == 1


def test_green_rejects_wrong_tls_peer(green, tmp_path):
    mcp, _ = green
    _, _, wrong_peer = cert_pair(tmp_path, "not-green")
    with pytest.raises(ssl.SSLCertVerificationError):
        tls_handshake(mcp._broker_client_options()["verify"], wrong_peer)


def test_green_rejects_ca_or_wrong_ip_even_if_configured(green, tmp_path, monkeypatch):
    mcp, _ = green
    pem, pin, _ = cert_pair(tmp_path, "fixture-ca", ca=True)
    monkeypatch.setattr(mcp, "_GREEN_CERT", pem)
    monkeypatch.setenv(PIN_ENV, pin)
    with pytest.raises(RuntimeError, match="Green530"):
        mcp._broker_client_options()
    pem, pin, peer = cert_pair(tmp_path, "wrong-ip", ip="127.0.0.2")
    monkeypatch.setattr(mcp, "_GREEN_CERT", pem)
    monkeypatch.setenv(PIN_ENV, pin)
    with pytest.raises(ssl.SSLCertVerificationError):
        tls_handshake(mcp._broker_client_options()["verify"], peer)


def test_green_launch_cannot_advertise_tools_without_configuration(mcp):
    with pytest.raises(RuntimeError, match="Green530"):
        mcp.main(["--green530"])


@pytest.mark.parametrize("key,value", [
    (URL_ENV, None), (URL_ENV, "http://127.0.0.1:18011"), (URL_ENV, "http://127.0.0.1:8011"),
    (URL_ENV, "https://public.invalid"), (URL_ENV, "http://api:8080"), (URL_ENV, URL + "/"),
    (PIN_ENV, None), (PIN_ENV, "0" * 64), ("AETHOS_INTERNAL_API_URL", "http://api:8080"),
])
async def test_green_refuses_missing_or_conflicting_config_before_transport(green, monkeypatch, key, value):
    mcp, _ = green
    if value is None:
        monkeypatch.delenv(key)
    else:
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(mcp.httpx, "AsyncClient", lambda **_: pytest.fail("unexpected transport"))
    with pytest.raises(RuntimeError, match="Green530"):
        await mcp._execute("read", "ctx-fixture", {})


def test_green_configuration_never_selects_legacy_implicitly(mcp, monkeypatch):
    assert mcp._broker_client_options() == {"base_url": "http://api:8080"}
    monkeypatch.setenv(URL_ENV, URL)
    with pytest.raises(RuntimeError, match="Green530"):
        mcp._broker_client_options()
