from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Dict, Optional, Tuple


SESSION_COOKIE_NAME = "atom_studio_session"
SESSION_TTL_SECONDS = 12 * 3600  # 12 hours


def hash_password(password: str, salt: Optional[bytes] = None) -> str:
    if len(password) < 4:
        raise ValueError("Password must be at least 4 characters.")
    salt_bytes = salt or secrets.token_bytes(16)
    dk = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt_bytes,
        n=16384,
        r=8,
        p=1,
        dklen=32,
    )
    return f"scrypt${salt_bytes.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    if not stored or not password:
        return False
    if stored.startswith("scrypt$"):
        parts = stored.split("$")
        if len(parts) != 3:
            return False
        try:
            salt = bytes.fromhex(parts[1])
            expected = bytes.fromhex(parts[2])
        except ValueError:
            return False
        dk = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=16384,
            r=8,
            p=1,
            dklen=len(expected),
        )
        return hmac.compare_digest(dk, expected)
    return hmac.compare_digest(password, stored)


class StudioAuthManager:
    """Password & signed-cookie session manager for ATOM Studio."""

    def __init__(
        self,
        enabled: bool = True,
        password_hash: str = "",
        plain_password: str = "",
        session_secret: str = "",
    ) -> None:
        self.enabled = enabled
        self._secret = (session_secret.strip() or secrets.token_hex(32)).encode("utf-8")
        if password_hash.strip():
            self._stored_credential = password_hash.strip()
        elif plain_password.strip():
            self._stored_credential = hash_password(plain_password.strip())
        else:
            self._stored_credential = ""

    @property
    def is_configured(self) -> bool:
        return bool(self._stored_credential)

    @property
    def session_secret_hex(self) -> str:
        return self._secret.decode("utf-8")

    @property
    def stored_hash(self) -> str:
        return self._stored_credential

    def setup_initial_password(self, new_password: str) -> str:
        if self.is_configured:
            raise PermissionError("Admin password is already set. Use change-password instead.")
        self._stored_credential = hash_password(new_password)
        return self._stored_credential

    def change_password(self, current_password: str, new_password: str) -> str:
        if self.is_configured and not verify_password(current_password, self._stored_credential):
            raise PermissionError("Current password is incorrect.")
        self._stored_credential = hash_password(new_password)
        return self._stored_credential

    def authenticate(self, password: str) -> bool:
        if not self.enabled:
            return True
        if not self.is_configured:
            return False
        return verify_password(password, self._stored_credential)

    def create_session_token(self, username: str = "admin") -> str:
        payload = json.dumps(
            {"u": username, "exp": int(time.time()) + SESSION_TTL_SECONDS},
            separators=(",", ":"),
        ).encode("utf-8")
        b64 = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
        sig = hmac.new(self._secret, b64.encode("ascii"), hashlib.sha256).hexdigest()
        return f"{b64}.{sig}"

    def verify_session_token(self, token: Optional[str]) -> bool:
        if not self.enabled:
            return True
        if not token or "." not in token or not self.is_configured:
            return False
        b64, sig = token.rsplit(".", 1)
        expected = hmac.new(self._secret, b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return False
        pad = "=" * ((4 - len(b64) % 4) % 4)
        try:
            data = json.loads(base64.urlsafe_b64decode(b64 + pad).decode("utf-8"))
        except Exception:
            return False
        return int(data.get("exp", 0)) > int(time.time())

    def status(self, token: Optional[str]) -> Dict[str, object]:
        return {
            "auth_enabled": self.enabled,
            "password_configured": self.is_configured,
            "authenticated": self.verify_session_token(token),
        }
