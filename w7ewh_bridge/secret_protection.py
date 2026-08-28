from __future__ import annotations

import base64
import hashlib
import logging
import sys
from typing import Any, Protocol

LOGGER = logging.getLogger(__name__)

SECRET_VERSION = 1
ENC_DPAPI = "dpapi"
ENC_LOCAL = "local"
_DESCRIPTION = "W7EWH MeshCore Discord Bridge"
_ENTROPY = b"W7EWH-MeshCore-Discord-Bridge-secrets-v1"
CRYPTPROTECT_UI_FORBIDDEN = 0x01


class SecretProtectionError(Exception):
    """Raised when a secret cannot be encrypted or decrypted."""


class SecretProtector(Protocol):
    name: str

    def encrypt(self, plaintext: str) -> str:
        """Return a base64-encoded protected payload."""

    def decrypt(self, payload: str) -> str:
        """Return the original plaintext."""


class LocalTestProtector:
    """Reversible protector for tests and non-Windows development only.

    This is not a security boundary. Windows builds use DPAPI instead.
    """

    name = ENC_LOCAL
    _key = hashlib.sha256(b"w7ewh-local-test-protector").digest()

    def encrypt(self, plaintext: str) -> str:
        data = plaintext.encode("utf-8")
        xored = bytes(
            byte ^ self._key[index % len(self._key)]
            for index, byte in enumerate(data)
        )
        return base64.b64encode(xored).decode("ascii")

    def decrypt(self, payload: str) -> str:
        try:
            xored = base64.b64decode(payload.encode("ascii"), validate=True)
        except (ValueError, UnicodeEncodeError) as exc:
            raise SecretProtectionError("Invalid local secret payload") from exc
        data = bytes(
            byte ^ self._key[index % len(self._key)]
            for index, byte in enumerate(xored)
        )
        return data.decode("utf-8")


class WindowsDpapiProtector:
    name = ENC_DPAPI

    def encrypt(self, plaintext: str) -> str:
        protected = _crypt_protect_data(plaintext.encode("utf-8"))
        return base64.b64encode(protected).decode("ascii")

    def decrypt(self, payload: str) -> str:
        try:
            protected = base64.b64decode(payload.encode("ascii"), validate=True)
        except (ValueError, UnicodeEncodeError) as exc:
            raise SecretProtectionError("Invalid DPAPI secret payload") from exc
        return _crypt_unprotect_data(protected).decode("utf-8")


_protector_override: SecretProtector | None = None


def set_protector_for_tests(protector: SecretProtector | None) -> None:
    global _protector_override
    _protector_override = protector


def get_protector() -> SecretProtector:
    if _protector_override is not None:
        return _protector_override
    if sys.platform == "win32":
        return WindowsDpapiProtector()
    return LocalTestProtector()


def is_encrypted_payload(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and value.get("v") == SECRET_VERSION
        and value.get("enc") in {ENC_DPAPI, ENC_LOCAL}
        and isinstance(value.get("data"), str)
        and value["data"]
    )


def wrap_secret(plaintext: str) -> Any:
    if plaintext == "":
        return ""
    protector = get_protector()
    return {
        "v": SECRET_VERSION,
        "enc": protector.name,
        "data": protector.encrypt(plaintext),
    }


def unwrap_secret(value: Any) -> tuple[str, Any | None, bool]:
    """Return (plaintext, preserved_payload, needs_migration).

    If decryption fails, plaintext is empty and preserved_payload is the original
    stored value so a later save will not destroy the ciphertext.
    """
    if value in (None, ""):
        return "", None, False
    if isinstance(value, str):
        return value, None, True
    if not is_encrypted_payload(value):
        LOGGER.warning(
            "Unrecognized secret encoding in settings; leaving the stored value unchanged."
        )
        return "", value, False

    protector = get_protector()
    if value["enc"] != protector.name:
        LOGGER.warning(
            "Stored secret uses %s protection, but this process provides %s; "
            "leaving the stored value unchanged.",
            value["enc"],
            protector.name,
        )
        return "", value, False

    try:
        return protector.decrypt(value["data"]), None, False
    except Exception:
        LOGGER.warning(
            "Could not decrypt a stored secret; leaving the saved value unchanged."
        )
        return "", value, False


def dump_secret(plaintext: str, preserved: Any | None) -> Any:
    if preserved is not None and not plaintext:
        return preserved
    return wrap_secret(plaintext)


def _crypt_protect_data(data: bytes) -> bytes:
    import ctypes

    blob_in, entropy, _keep = _windows_blobs(data)
    blob_out = _data_blob_type()()
    crypt32, kernel32 = _windows_libs()
    if not crypt32.CryptProtectData(
        ctypes.byref(blob_in),
        _DESCRIPTION,
        ctypes.byref(entropy),
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(blob_out),
    ):
        raise SecretProtectionError(
            f"CryptProtectData failed ({_windows_last_error()})"
        )
    try:
        return ctypes_string_at(blob_out)
    finally:
        _windows_local_free(kernel32, blob_out)


def _crypt_unprotect_data(data: bytes) -> bytes:
    import ctypes

    blob_in, entropy, _keep = _windows_blobs(data)
    blob_out = _data_blob_type()()
    crypt32, kernel32 = _windows_libs()
    if not crypt32.CryptUnprotectData(
        ctypes.byref(blob_in),
        None,
        ctypes.byref(entropy),
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(blob_out),
    ):
        raise SecretProtectionError(
            f"CryptUnprotectData failed ({_windows_last_error()})"
        )
    try:
        return ctypes_string_at(blob_out)
    finally:
        _windows_local_free(kernel32, blob_out)


def _windows_libs() -> tuple[Any, Any]:
    import ctypes

    return ctypes.windll.crypt32, ctypes.windll.kernel32


def _data_blob_type() -> Any:
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_byte)),
        ]

    return DATA_BLOB


def _windows_blobs(data: bytes) -> tuple[Any, Any, tuple[Any, Any]]:
    import ctypes

    data_blob_type = _data_blob_type()
    data_buffer = (ctypes.c_byte * len(data)).from_buffer_copy(data)
    entropy_buffer = (ctypes.c_byte * len(_ENTROPY)).from_buffer_copy(_ENTROPY)
    blob_in = data_blob_type(len(data), data_buffer)
    entropy = data_blob_type(len(_ENTROPY), entropy_buffer)
    return blob_in, entropy, (data_buffer, entropy_buffer)


def ctypes_string_at(blob: Any) -> bytes:
    import ctypes

    return ctypes.string_at(blob.pbData, blob.cbData)


def _windows_local_free(kernel32: Any, blob: Any) -> None:
    if blob.pbData:
        kernel32.LocalFree(blob.pbData)


def _windows_last_error() -> int:
    import ctypes

    return ctypes.GetLastError()
