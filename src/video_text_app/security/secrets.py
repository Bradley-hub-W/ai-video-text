"""Encrypted storage for the cloud model API key.

The key never goes into ``config.json``, results, exports or logs. On Windows the
payload is encrypted with DPAPI scoped to the current user, so a copied file is
useless on another account or machine. Elsewhere the file relies on 0600 file
permissions and reports that weaker mode through :attr:`ApiKeyStore.encryption`.
"""

from __future__ import annotations

import base64
import ctypes
import json
import os
from ctypes import POINTER, c_char, c_void_p, wintypes
from pathlib import Path

MAGIC = b"AIVTKEY\x01"
_MODE_DPAPI = b"\x01"
_MODE_FILE = b"\x00"
_ENTROPY = b"ai-video-text/llm-api-key/v1"
_MAX_KEY_CHARS = 4096


class SecretStoreError(RuntimeError):
    """Raised when the local secret file cannot be read or written safely."""


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", POINTER(c_char))]


def _blob(data: bytes) -> tuple[_DataBlob, ctypes.Array[c_char]]:
    """Build a DATA_BLOB that keeps its backing buffer alive."""

    buffer = ctypes.create_string_buffer(data, len(data))
    return _DataBlob(len(data), ctypes.cast(buffer, POINTER(c_char))), buffer


def _dpapi_available() -> bool:
    return os.name == "nt"


def _dpapi(data: bytes, *, protect: bool) -> bytes:
    """Encrypt or decrypt bytes with the current Windows user's DPAPI key."""

    if not _dpapi_available():
        raise SecretStoreError("当前平台不支持 DPAPI 加密。")
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [c_void_p]
    kernel32.LocalFree.restype = c_void_p

    in_blob, _in_buffer = _blob(data)
    entropy_blob, _entropy_buffer = _blob(_ENTROPY)
    out_blob = _DataBlob()
    function = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = function(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(entropy_blob),
        None,
        None,
        0x1,  # CRYPTPROTECT_UI_FORBIDDEN
        ctypes.byref(out_blob),
    )
    if not ok:
        code = ctypes.get_last_error()
        raise SecretStoreError(
            f"系统加密接口调用失败（错误码 {code}）。"
            if protect
            else "无法解密已保存的密钥；它可能由其他 Windows 用户或计算机创建。"
        )
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, c_void_p))


class ApiKeyStore:
    """Reads and writes API keys, encrypted when the platform allows it.

    The payload is a mapping from saved model-profile id to key. A legacy file
    that only holds one raw key is read transparently under the empty id.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    # ------------------------------------------------------------------ public
    @property
    def exists(self) -> bool:
        return self.path.is_file()

    @property
    def encryption(self) -> str:
        if not self.path.is_file():
            return "none"
        try:
            mode = self.path.read_bytes()[len(MAGIC) : len(MAGIC) + 1]
        except OSError:
            return "unknown"
        return "dpapi" if mode == _MODE_DPAPI else "file"

    def load_all(self) -> dict[str, str]:
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return {}
        except OSError as exc:  # pragma: no cover - depends on host permissions
            raise SecretStoreError(f"无法读取密钥文件：{exc.strerror or exc}") from exc
        if not raw.startswith(MAGIC) or len(raw) <= len(MAGIC):
            raise SecretStoreError("密钥文件格式无效，请在设置中重新保存。")
        mode = raw[len(MAGIC) : len(MAGIC) + 1]
        payload = raw[len(MAGIC) + 1 :]
        try:
            if mode == _MODE_DPAPI:
                text = _dpapi(payload, protect=False).decode("utf-8")
            else:
                text = base64.b64decode(payload).decode("utf-8")
        except (SecretStoreError, UnicodeDecodeError, ValueError) as exc:
            raise SecretStoreError(f"密钥无法解密：{exc}") from exc
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = None
        if isinstance(parsed, dict) and isinstance(parsed.get("keys"), dict):
            keys: dict[str, str] = {}
            for profile_id, value in parsed["keys"].items():
                key = str(value).strip()
                if key and len(key) <= _MAX_KEY_CHARS:
                    keys[str(profile_id)] = key
            return keys
        key = text.strip()
        return {"": key} if key else {}

    def save_all(self, keys: dict[str, str]) -> None:
        cleaned: dict[str, str] = {}
        for profile_id, value in keys.items():
            key = str(value).strip()
            if not key:
                continue
            if len(key) > _MAX_KEY_CHARS:
                raise SecretStoreError("API Key 过长，请检查是否粘贴了多余内容。")
            if any(char in key for char in "\r\n"):
                raise SecretStoreError("API Key 不能包含换行。")
            cleaned[str(profile_id)] = key
        if not cleaned:
            self.clear()
            return
        payload_text = json.dumps(
            {"version": 2, "keys": cleaned}, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        if _dpapi_available():
            mode, payload = _MODE_DPAPI, _dpapi(payload_text, protect=True)
        else:
            mode, payload = _MODE_FILE, base64.b64encode(payload_text)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        try:
            temporary.write_bytes(MAGIC + mode + payload)
            os.chmod(temporary, 0o600)
            os.replace(temporary, self.path)
        except OSError as exc:
            temporary.unlink(missing_ok=True)
            raise SecretStoreError(f"无法保存密钥：{exc.strerror or exc}") from exc

    def get(self, profile_id: str = "") -> str | None:
        return self.load_all().get(profile_id)

    def load(self) -> str | None:
        keys = self.load_all()
        if "" in keys:
            return keys[""]
        values = list(dict.fromkeys(keys.values()))
        return values[0] if len(values) == 1 else None

    def save(self, key: str, profile_id: str = "") -> None:
        keys = self.load_all()
        if key.strip():
            keys[profile_id] = key
        else:
            keys.pop(profile_id, None)
        self.save_all(keys)

    def clear(self, profile_id: str | None = None) -> None:
        if profile_id is not None:
            keys = self.load_all()
            keys.pop(profile_id, None)
            self.save_all(keys)
            return
        try:
            self.path.unlink(missing_ok=True)
        except OSError as exc:  # pragma: no cover - host dependent
            raise SecretStoreError(f"无法删除密钥文件：{exc.strerror or exc}") from exc
