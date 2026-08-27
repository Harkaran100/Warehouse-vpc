"""P2-028 platform-safe AWS CRT client-certificate context tests."""

from __future__ import annotations

import os
import stat
import tempfile as stdlib_tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID

from warehouse_vpc.edge import aws_tls


def _credential() -> tuple[bytes, bytes]:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "inst_" + "a" * 32)])
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(datetime.now(UTC) - timedelta(minutes=1))
        .not_valid_after(datetime.now(UTC) + timedelta(days=1))
        .sign(key, hashes.SHA256())
        .public_bytes(serialization.Encoding.PEM)
    )
    private_key = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return certificate, private_key


def _private_mkstemp(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    original = stdlib_tempfile.mkstemp

    def create(*, prefix: str, suffix: str) -> tuple[int, str]:
        return original(dir=tmp_path, prefix=prefix, suffix=suffix)

    monkeypatch.setattr("warehouse_vpc.edge.aws_tls.tempfile.mkstemp", create)


def test_non_apple_hosts_keep_credentials_in_memory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    context = object()

    class Options:
        @staticmethod
        def create_client_with_mtls(**arguments: object) -> object:
            captured.update(arguments)
            return object()

    monkeypatch.setattr("warehouse_vpc.edge.aws_tls.sys.platform", "linux")
    monkeypatch.setattr(
        aws_tls,
        "io",
        SimpleNamespace(
            TlsContextOptions=Options,
            ClientTlsContext=lambda _options: context,
        ),
    )

    actual = aws_tls.create_client_mtls_context(
        device_certificate=b"certificate-memory",
        device_private_key=b"private-key-memory",
    )

    assert actual is context
    assert captured == {
        "cert_buffer": b"certificate-memory",
        "key_buffer": b"private-key-memory",
    }


def test_macos_uses_encrypted_private_package_and_removes_it(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    certificate, private_key = _credential()
    captured: dict[str, object] = {}
    context = object()

    class Options:
        @staticmethod
        def create_client_with_mtls_pkcs12(path: str, password: str) -> object:
            captured["path"] = path
            captured["password"] = password
            captured["mode"] = stat.S_IMODE(os.stat(path).st_mode)
            captured["package"] = Path(path).read_bytes()
            return object()

    _private_mkstemp(monkeypatch, tmp_path)
    monkeypatch.setattr("warehouse_vpc.edge.aws_tls.sys.platform", "darwin")
    monkeypatch.setattr(
        aws_tls,
        "io",
        SimpleNamespace(
            TlsContextOptions=Options,
            ClientTlsContext=lambda _options: context,
        ),
    )

    actual = aws_tls.create_client_mtls_context(
        device_certificate=certificate,
        device_private_key=private_key,
    )

    path = Path(cast(str, captured["path"]))
    package = cast(bytes, captured["package"])
    password = cast(str, captured["password"]).encode("ascii")
    loaded_key, loaded_certificate, _ = pkcs12.load_key_and_certificates(
        package,
        password,
    )
    assert actual is context
    assert captured["mode"] == 0o600
    assert not path.exists()
    assert b"PRIVATE KEY" not in package
    assert loaded_key is not None
    assert loaded_certificate == x509.load_pem_x509_certificate(certificate)


def test_macos_removes_private_package_when_context_creation_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    certificate, private_key = _credential()
    captured: dict[str, str] = {}

    class Options:
        @staticmethod
        def create_client_with_mtls_pkcs12(path: str, _password: str) -> object:
            captured["path"] = path
            return object()

    def fail(_options: object) -> object:
        raise RuntimeError("synthetic provider failure")

    _private_mkstemp(monkeypatch, tmp_path)
    monkeypatch.setattr("warehouse_vpc.edge.aws_tls.sys.platform", "darwin")
    monkeypatch.setattr(
        aws_tls,
        "io",
        SimpleNamespace(
            TlsContextOptions=Options,
            ClientTlsContext=fail,
        ),
    )

    with pytest.raises(RuntimeError, match="synthetic provider failure"):
        aws_tls.create_client_mtls_context(
            device_certificate=certificate,
            device_private_key=private_key,
        )

    assert not Path(captured["path"]).exists()
