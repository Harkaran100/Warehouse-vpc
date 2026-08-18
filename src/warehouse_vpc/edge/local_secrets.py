"""Protected local-secret boundary for the macOS development edge host."""

from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from warehouse_vpc.contracts.identity import IdentityKind, require_identity

_KEYCHAIN_SERVICE = "com.warehouse-vpc.edge.v1"
_MAX_SECRET_BYTES = 64 * 1024
_ERR_SEC_ITEM_NOT_FOUND = -25300
_ERR_SEC_DUPLICATE_ITEM = -25299
_ERR_SEC_SUCCESS = 0
_CF_STRING_ENCODING_UTF8 = 0x08000100


class _CFDictionaryKeyCallbacks(ctypes.Structure):
    _fields_ = (
        ("version", ctypes.c_long),
        ("retain", ctypes.c_void_p),
        ("release", ctypes.c_void_p),
        ("copy_description", ctypes.c_void_p),
        ("equal", ctypes.c_void_p),
        ("hash", ctypes.c_void_p),
    )


class _CFDictionaryValueCallbacks(ctypes.Structure):
    _fields_ = (
        ("version", ctypes.c_long),
        ("retain", ctypes.c_void_p),
        ("release", ctypes.c_void_p),
        ("copy_description", ctypes.c_void_p),
        ("equal", ctypes.c_void_p),
    )


class LocalSecretStoreError(RuntimeError):
    """A protected local-secret operation failed without exposing its value."""


class LocalSecretPurpose(StrEnum):
    """Fixed local names; secret bytes are never represented in ordinary state."""

    DEVICE_PRIVATE_KEY = "device_private_key"
    DEVICE_CERTIFICATE = "device_certificate"
    DEVICE_NEXT_PRIVATE_KEY = "device_next_private_key"
    DEVICE_NEXT_CERTIFICATE = "device_next_certificate"
    DEVICE_PREVIOUS_PRIVATE_KEY = "device_previous_private_key"
    DEVICE_PREVIOUS_CERTIFICATE = "device_previous_certificate"
    RTSP_CREDENTIAL = "rtsp_credential"


@dataclass(frozen=True)
class LocalSecretRef:
    installation_id: str
    purpose: LocalSecretPurpose

    def __post_init__(self) -> None:
        require_identity(
            self.installation_id,
            IdentityKind.AGENT_INSTALLATION,
            "installation_id",
        )
        if not isinstance(self.purpose, LocalSecretPurpose):
            raise TypeError("purpose must be a LocalSecretPurpose")

    @property
    def account(self) -> str:
        return f"{self.installation_id}:{self.purpose.value}"


class LocalSecretStore(Protocol):
    def read(self, reference: LocalSecretRef) -> bytes | None: ...

    def replace(self, reference: LocalSecretRef, value: bytes) -> None: ...

    def remove(self, reference: LocalSecretRef) -> bool: ...


class _KeychainApi(Protocol):
    def read(self, service: str, account: str) -> bytes | None: ...

    def replace(self, service: str, account: str, value: bytes) -> None: ...

    def remove(self, service: str, account: str) -> bool: ...


class _MacOSSecurityApi:
    """Small ctypes binding that keeps secret bytes out of subprocess argv."""

    # Mypy evaluates platform guards statically. On Linux it correctly sees
    # ``__init__`` exits before macOS framework setup, so it cannot infer these
    # instance attributes from assignments below. Declare the macOS-only
    # ctypes handles and opaque CoreFoundation values here so both Linux CI and
    # Darwin development checks validate the same class shape. Runtime Linux
    # use still fails before any framework is loaded.
    _security: ctypes.CDLL
    _core: ctypes.CDLL
    _dictionary_key_callbacks: int
    _dictionary_value_callbacks: int
    _class: int
    _generic_password: int
    _service: int
    _account: int
    _value_data: int
    _return_data: int
    _match_limit: int
    _match_limit_one: int
    _accessible: int
    _after_first_unlock: int
    _true: int

    def __init__(self) -> None:
        if sys.platform != "darwin":
            raise LocalSecretStoreError("macOS Keychain is unavailable on this platform")
        try:
            self._security = ctypes.CDLL(
                "/System/Library/Frameworks/Security.framework/Security"
            )
            self._core = ctypes.CDLL(
                "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
            )
        except OSError as exc:
            raise LocalSecretStoreError("macOS Security framework is unavailable") from exc

        self._core.CFStringCreateWithCString.restype = ctypes.c_void_p
        self._core.CFStringCreateWithCString.argtypes = (
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_uint32,
        )
        self._core.CFDataCreate.restype = ctypes.c_void_p
        self._core.CFDataCreate.argtypes = (
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_ubyte),
            ctypes.c_long,
        )
        self._core.CFDataGetLength.restype = ctypes.c_long
        self._core.CFDataGetLength.argtypes = (ctypes.c_void_p,)
        self._core.CFDataGetBytePtr.restype = ctypes.POINTER(ctypes.c_ubyte)
        self._core.CFDataGetBytePtr.argtypes = (ctypes.c_void_p,)
        self._core.CFDictionaryCreateMutable.restype = ctypes.c_void_p
        self._core.CFDictionaryCreateMutable.argtypes = (
            ctypes.c_void_p,
            ctypes.c_long,
            ctypes.c_void_p,
            ctypes.c_void_p,
        )
        self._core.CFDictionarySetValue.argtypes = (
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
        )
        self._core.CFRelease.argtypes = (ctypes.c_void_p,)
        self._security.SecItemAdd.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
        self._security.SecItemAdd.restype = ctypes.c_int32
        self._security.SecItemCopyMatching.argtypes = (
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        )
        self._security.SecItemCopyMatching.restype = ctypes.c_int32
        self._security.SecItemUpdate.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
        self._security.SecItemUpdate.restype = ctypes.c_int32
        self._security.SecItemDelete.argtypes = (ctypes.c_void_p,)
        self._security.SecItemDelete.restype = ctypes.c_int32

        self._dictionary_key_callbacks = ctypes.addressof(
            _CFDictionaryKeyCallbacks.in_dll(self._core, "kCFTypeDictionaryKeyCallBacks")
        )
        self._dictionary_value_callbacks = ctypes.addressof(
            _CFDictionaryValueCallbacks.in_dll(self._core, "kCFTypeDictionaryValueCallBacks")
        )

        self._class = self._constant("kSecClass")
        self._generic_password = self._constant("kSecClassGenericPassword")
        self._service = self._constant("kSecAttrService")
        self._account = self._constant("kSecAttrAccount")
        self._value_data = self._constant("kSecValueData")
        self._return_data = self._constant("kSecReturnData")
        self._match_limit = self._constant("kSecMatchLimit")
        self._match_limit_one = self._constant("kSecMatchLimitOne")
        self._accessible = self._constant("kSecAttrAccessible")
        self._after_first_unlock = self._constant(
            "kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly"
        )
        true_value = ctypes.c_void_p.in_dll(self._core, "kCFBooleanTrue").value
        if not true_value:
            raise LocalSecretStoreError("macOS Keychain boolean constant is unavailable")
        self._true = int(true_value)

    def read(self, service: str, account: str) -> bytes | None:
        query, owned = self._query(service, account)
        result = ctypes.c_void_p()
        try:
            self._set(query, self._return_data, self._true)
            self._set(query, self._match_limit, self._match_limit_one)
            status = self._security.SecItemCopyMatching(query, ctypes.byref(result))
            if status == _ERR_SEC_ITEM_NOT_FOUND:
                return None
            self._require_success(status, "read")
            length = self._core.CFDataGetLength(result)
            pointer = self._core.CFDataGetBytePtr(result)
            return bytes(pointer[:length])
        finally:
            if result.value:
                self._release(result.value)
            self._release_all(owned)
            self._release(query)

    def replace(self, service: str, account: str, value: bytes) -> None:
        query, query_owned = self._query(service, account)
        attributes, attributes_owned = self._dictionary()
        secret_data = self._data(value)
        attributes_owned.append(secret_data)
        try:
            self._set(attributes, self._value_data, secret_data)
            status = self._security.SecItemUpdate(query, attributes)
            if status == _ERR_SEC_ITEM_NOT_FOUND:
                add, add_owned = self._query(service, account)
                try:
                    self._set(add, self._value_data, secret_data)
                    self._set(add, self._accessible, self._after_first_unlock)
                    status = self._security.SecItemAdd(add, None)
                    if status == _ERR_SEC_DUPLICATE_ITEM:
                        status = self._security.SecItemUpdate(query, attributes)
                    self._require_success(status, "replace")
                finally:
                    self._release_all(add_owned)
                    self._release(add)
            else:
                self._require_success(status, "replace")
        finally:
            self._release_all(attributes_owned)
            self._release(attributes)
            self._release_all(query_owned)
            self._release(query)

    def remove(self, service: str, account: str) -> bool:
        query, owned = self._query(service, account)
        try:
            status = self._security.SecItemDelete(query)
            if status == _ERR_SEC_ITEM_NOT_FOUND:
                return False
            self._require_success(status, "remove")
            return True
        finally:
            self._release_all(owned)
            self._release(query)

    def _query(self, service: str, account: str) -> tuple[int, list[int]]:
        dictionary, owned = self._dictionary()
        service_value = self._string(service)
        account_value = self._string(account)
        owned.extend((service_value, account_value))
        self._set(dictionary, self._class, self._generic_password)
        self._set(dictionary, self._service, service_value)
        self._set(dictionary, self._account, account_value)
        return dictionary, owned

    def _dictionary(self) -> tuple[int, list[int]]:
        dictionary = self._core.CFDictionaryCreateMutable(
            None,
            0,
            self._dictionary_key_callbacks,
            self._dictionary_value_callbacks,
        )
        if not dictionary:
            raise LocalSecretStoreError("could not allocate macOS Keychain request")
        return dictionary, []

    def _string(self, value: str) -> int:
        created = self._core.CFStringCreateWithCString(
            None,
            value.encode("utf-8"),
            _CF_STRING_ENCODING_UTF8,
        )
        if not created:
            raise LocalSecretStoreError("could not allocate macOS Keychain attribute")
        return int(created)

    def _data(self, value: bytes) -> int:
        copied = (ctypes.c_ubyte * len(value)).from_buffer_copy(value)
        created = self._core.CFDataCreate(None, copied, len(value))
        if not created:
            raise LocalSecretStoreError("could not allocate macOS Keychain secret data")
        return int(created)

    def _constant(self, name: str) -> int:
        value = ctypes.c_void_p.in_dll(self._security, name).value
        if not value:
            raise LocalSecretStoreError("macOS Keychain constant is unavailable")
        return int(value)

    def _set(self, dictionary: int, key: int, value: int) -> None:
        self._core.CFDictionarySetValue(dictionary, key, value)

    def _release_all(self, values: list[int]) -> None:
        for value in values:
            self._release(value)

    def _release(self, value: int) -> None:
        if value:
            self._core.CFRelease(value)

    @staticmethod
    def _require_success(status: int, operation: str) -> None:
        if status != _ERR_SEC_SUCCESS:
            raise LocalSecretStoreError(f"macOS Keychain {operation} failed with status {status}")


class MacOSKeychainSecretStore:
    """Read, atomically replace, and remove local secret bytes in Keychain."""

    def __init__(self, api: _KeychainApi | None = None) -> None:
        self._api = api or _MacOSSecurityApi()

    def read(self, reference: LocalSecretRef) -> bytes | None:
        return self._api.read(_KEYCHAIN_SERVICE, reference.account)

    def replace(self, reference: LocalSecretRef, value: bytes) -> None:
        if not isinstance(value, bytes) or not 1 <= len(value) <= _MAX_SECRET_BYTES:
            raise ValueError("local secret value must contain 1 to 65536 bytes")
        self._api.replace(_KEYCHAIN_SERVICE, reference.account, value)

    def remove(self, reference: LocalSecretRef) -> bool:
        return self._api.remove(_KEYCHAIN_SERVICE, reference.account)
