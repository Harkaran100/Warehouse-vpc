"""Platform-safe AWS CRT client-certificate context construction."""

from __future__ import annotations

import os
import secrets
import sys
import tempfile
from typing import Any

from awscrt import io  # type: ignore[import-untyped]
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import pkcs12


class AwsTlsContextError(RuntimeError):
    """The protected client-certificate context could not be constructed safely."""


def create_client_mtls_context(
    *,
    device_certificate: bytes,
    device_private_key: bytes,
) -> Any:
    """Create one CRT mTLS context without ever writing a plaintext key file.

    AWS CRT accepts PEM buffers on non-Apple hosts. Apple's TLS backend instead
    requires a PKCS#12 path, so macOS receives a randomly encrypted, mode-0600
    package that is removed immediately after the TLS context imports it.
    """

    if sys.platform != "darwin":
        options = io.TlsContextOptions.create_client_with_mtls(
            cert_buffer=device_certificate,
            key_buffer=device_private_key,
        )
        return io.ClientTlsContext(options)
    return _create_macos_client_mtls_context(
        device_certificate=device_certificate,
        device_private_key=device_private_key,
    )


def _create_macos_client_mtls_context(
    *,
    device_certificate: bytes,
    device_private_key: bytes,
) -> Any:
    try:
        certificate = x509.load_pem_x509_certificate(device_certificate)
        private_key = serialization.load_pem_private_key(
            device_private_key,
            password=None,
        )
    except (TypeError, ValueError) as exc:
        raise AwsTlsContextError("protected mTLS credential is invalid") from exc
    if (
        not isinstance(private_key, ec.EllipticCurvePrivateKey)
        or private_key.curve.name != "secp256r1"
    ):
        raise AwsTlsContextError("protected mTLS credential is invalid")

    password = secrets.token_urlsafe(48)
    try:
        package = pkcs12.serialize_key_and_certificates(
            name=b"warehouse-vpc-device",
            key=private_key,
            cert=certificate,
            cas=None,
            encryption_algorithm=serialization.BestAvailableEncryption(
                password.encode("ascii")
            ),
        )
    except (TypeError, ValueError) as exc:
        raise AwsTlsContextError("protected mTLS credential is invalid") from exc

    descriptor, path = tempfile.mkstemp(
        prefix="warehouse-vpc-mtls-",
        suffix=".p12",
    )
    descriptor_open = True
    try:
        os.fchmod(descriptor, 0o600)
        handle = os.fdopen(descriptor, "wb")
        descriptor_open = False
        with handle:
            handle.write(package)
            handle.flush()
            os.fsync(handle.fileno())
        options = io.TlsContextOptions.create_client_with_mtls_pkcs12(
            path,
            password,
        )
        return io.ClientTlsContext(options)
    finally:
        if descriptor_open:
            os.close(descriptor)
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise AwsTlsContextError(
                "temporary encrypted mTLS package cleanup failed"
            ) from exc


__all__ = ["AwsTlsContextError", "create_client_mtls_context"]
