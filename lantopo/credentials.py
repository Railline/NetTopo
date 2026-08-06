from __future__ import annotations

import base64
import copy
import ctypes
import os
from ctypes import wintypes
from dataclasses import dataclass
from typing import Any

from lantopo.i18n import tr


SECRET_FIELDS = frozenset({"community", "auth_key", "privacy_key"})
SECRET_MARKER = "dpapi-current-user-v1"
_MARKER_FIELD = "_nettopo_secret"
_DATA_FIELD = "data"
_ENTROPY = b"NetTopo SNMP credentials v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01


class CredentialProtectionError(RuntimeError):
    """Raised when credentials cannot be protected without writing plaintext."""


@dataclass(frozen=True)
class CredentialLoadReport:
    legacy_plaintext_fields: int = 0
    unavailable_fields: int = 0


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(wintypes.BYTE)),
    ]


def _input_blob(data: bytes) -> tuple[_DataBlob, ctypes.Array[Any]]:
    buffer = (wintypes.BYTE * len(data)).from_buffer_copy(data)
    blob = _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(wintypes.BYTE)))
    return blob, buffer


def _windows_libraries() -> tuple[Any, Any]:
    if os.name != "nt":
        raise CredentialProtectionError(
            tr("La protection DPAPI des identifiants SNMP est disponible uniquement sous Windows.")
        )

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    return crypt32, kernel32


def protect_secret(value: str) -> dict[str, str]:
    crypt32, kernel32 = _windows_libraries()
    source, source_buffer = _input_blob(value.encode("utf-8"))
    entropy, entropy_buffer = _input_blob(_ENTROPY)
    protected = _DataBlob()

    if not crypt32.CryptProtectData(
        ctypes.byref(source),
        "NetTopo SNMP credential",
        ctypes.byref(entropy),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(protected),
    ):
        error = ctypes.get_last_error()
        raise CredentialProtectionError(
            tr("Windows n'a pas pu protéger les identifiants SNMP (erreur {error}).", error=error)
        )

    try:
        encrypted = ctypes.string_at(protected.pbData, protected.cbData)
    finally:
        if protected.pbData:
            kernel32.LocalFree(ctypes.cast(protected.pbData, ctypes.c_void_p))

    return {
        _MARKER_FIELD: SECRET_MARKER,
        _DATA_FIELD: base64.b64encode(encrypted).decode("ascii"),
    }


def unprotect_secret(value: dict[str, Any]) -> str:
    if value.get(_MARKER_FIELD) != SECRET_MARKER:
        raise CredentialProtectionError(tr("Format d'identifiant protégé inconnu."))
    encoded = value.get(_DATA_FIELD)
    if not isinstance(encoded, str) or not encoded:
        raise CredentialProtectionError(tr("Identifiant protégé incomplet."))
    try:
        encrypted = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError) as error:
        raise CredentialProtectionError(tr("Identifiant protégé invalide.")) from error

    crypt32, kernel32 = _windows_libraries()
    source, source_buffer = _input_blob(encrypted)
    entropy, entropy_buffer = _input_blob(_ENTROPY)
    clear = _DataBlob()
    description = wintypes.LPWSTR()

    if not crypt32.CryptUnprotectData(
        ctypes.byref(source),
        ctypes.byref(description),
        ctypes.byref(entropy),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(clear),
    ):
        error = ctypes.get_last_error()
        raise CredentialProtectionError(
            tr("Windows n'a pas pu déchiffrer un identifiant SNMP (erreur {error}).", error=error)
        )

    try:
        return ctypes.string_at(clear.pbData, clear.cbData).decode("utf-8")
    except UnicodeDecodeError as error:
        raise CredentialProtectionError(tr("Identifiant protégé invalide.")) from error
    finally:
        if clear.pbData:
            kernel32.LocalFree(ctypes.cast(clear.pbData, ctypes.c_void_p))
        if description:
            kernel32.LocalFree(ctypes.cast(description, ctypes.c_void_p))


def protect_project_payload(payload: dict[str, Any]) -> dict[str, Any]:
    protected = copy.deepcopy(payload)
    _protect_values(protected)
    return protected


def unprotect_project_payload(
    payload: dict[str, Any],
) -> tuple[dict[str, Any], CredentialLoadReport]:
    clear = copy.deepcopy(payload)
    legacy_count, unavailable_count = _unprotect_values(clear)
    return clear, CredentialLoadReport(legacy_count, unavailable_count)


def _protect_values(value: Any) -> None:
    if isinstance(value, dict):
        for key, item in list(value.items()):
            if key in SECRET_FIELDS:
                if _is_protected_secret(item) or item in (None, ""):
                    continue
                value[key] = protect_secret(str(item))
            else:
                _protect_values(item)
    elif isinstance(value, list):
        for item in value:
            _protect_values(item)


def _unprotect_values(value: Any) -> tuple[int, int]:
    legacy_count = 0
    unavailable_count = 0
    if isinstance(value, dict):
        for key, item in list(value.items()):
            if key in SECRET_FIELDS:
                if _is_protected_secret(item):
                    try:
                        value[key] = unprotect_secret(item)
                    except CredentialProtectionError:
                        value[key] = ""
                        unavailable_count += 1
                elif isinstance(item, str) and item:
                    legacy_count += 1
            else:
                legacy, unavailable = _unprotect_values(item)
                legacy_count += legacy
                unavailable_count += unavailable
    elif isinstance(value, list):
        for item in value:
            legacy, unavailable = _unprotect_values(item)
            legacy_count += legacy
            unavailable_count += unavailable
    return legacy_count, unavailable_count


def _is_protected_secret(value: Any) -> bool:
    return isinstance(value, dict) and value.get(_MARKER_FIELD) == SECRET_MARKER
