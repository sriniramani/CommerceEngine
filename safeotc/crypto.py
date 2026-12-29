"""AES-256-GCM envelope encryption, key derivation, signatures and signed links.

Each value gets its own random data key. A key provider (Cloud KMS, AWS KMS, Azure Key Vault or a
local key in dev) wraps that key, so the database alone reveals nothing.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any, Protocol

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from safeotc.config import Settings


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class KeyProvider(Protocol):
    def wrap(self, key: bytes) -> bytes: ...
    def unwrap(self, wrapped: bytes) -> bytes: ...


class LocalKeys:
    """Wraps data keys with a key held by this process. For development only."""

    def __init__(self, master: bytes) -> None:
        self._aes = AESGCM(master)

    def wrap(self, key: bytes) -> bytes:
        nonce = os.urandom(12)
        return nonce + self._aes.encrypt(nonce, key, b"safeotc-dek")

    def unwrap(self, wrapped: bytes) -> bytes:
        return self._aes.decrypt(wrapped[:12], wrapped[12:], b"safeotc-dek")


class GcpKms:
    """``SAFEOTC_KMS_KEY=projects/.../cryptoKeys/...``"""

    def __init__(self, name: str) -> None:
        from google.cloud import kms

        self._name, self._client = name, kms.KeyManagementServiceClient()

    def wrap(self, key: bytes) -> bytes:
        return self._client.encrypt(request={"name": self._name, "plaintext": key}).ciphertext

    def unwrap(self, wrapped: bytes) -> bytes:
        return self._client.decrypt(request={"name": self._name, "ciphertext": wrapped}).plaintext


class AwsKms:
    """``SAFEOTC_KMS_KEY=arn:aws:kms:...``"""

    def __init__(self, key_id: str) -> None:
        import boto3

        self._id, self._client = key_id, boto3.client("kms")

    def wrap(self, key: bytes) -> bytes:
        return self._client.encrypt(KeyId=self._id, Plaintext=key)["CiphertextBlob"]

    def unwrap(self, wrapped: bytes) -> bytes:
        return self._client.decrypt(KeyId=self._id, CiphertextBlob=wrapped)["Plaintext"]


class AzureKeyVault:
    """``SAFEOTC_KMS_KEY=https://<vault>.vault.azure.net/keys/<name>/<version>`` (an RSA key)."""

    def __init__(self, key_id: str) -> None:
        from azure.identity import DefaultAzureCredential
        from azure.keyvault.keys.crypto import CryptographyClient, KeyWrapAlgorithm

        self._alg = KeyWrapAlgorithm.rsa_oaep_256
        self._client = CryptographyClient(key_id, credential=DefaultAzureCredential())

    def wrap(self, key: bytes) -> bytes:
        return self._client.wrap_key(self._alg, key).encrypted_key

    def unwrap(self, wrapped: bytes) -> bytes:
        return self._client.unwrap_key(self._alg, wrapped).key


def _app_secret(settings: Settings) -> bytes:
    if settings.app_secret:
        raw = unb64(settings.app_secret)
        if len(raw) < 32:
            raise RuntimeError("SAFEOTC_APP_SECRET must be at least 32 random bytes, base64url")
        return raw
    if not settings.dev:
        raise RuntimeError("Set SAFEOTC_APP_SECRET, or SAFEOTC_ENV=dev for a local test key")
    path = settings.data_dir / "dev-secret.key"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(b64(secrets.token_bytes(32)), encoding="ascii")
    return unb64(path.read_text(encoding="ascii"))


class Crypto:
    def __init__(self, settings: Settings) -> None:
        secret = _app_secret(settings)

        def derive(purpose: str) -> bytes:
            return HKDF(hashes.SHA256(), 32, None, f"safeotc/{purpose}".encode()).derive(secret)

        if settings.kms == "local":
            if not settings.dev:
                raise RuntimeError("Set SAFEOTC_KMS to gcp, aws or azure outside development")
            self.keys: KeyProvider = LocalKeys(derive("wrap"))
        else:
            provider = {"gcp": GcpKms, "aws": AwsKms, "azure": AzureKeyVault}[settings.kms]
            self.keys = provider(settings.kms_key)
        self._link, self._index = derive("signed-link"), derive("blind-index")
        self._sign = Ed25519PrivateKey.from_private_bytes(derive("approval-signature"))

    # --- fields -----------------------------------------------------------------------

    def seal(self, value: Any, context: str) -> str:
        """Encrypt JSON. ``context`` (such as "session:<id>") stops values being swapped around."""
        key, nonce = AESGCM.generate_key(256), os.urandom(12)
        body = AESGCM(key).encrypt(nonce, json.dumps(value).encode(), context.encode())
        return ".".join(("v1", b64(self.keys.wrap(key)), b64(nonce), b64(body)))

    def open(self, sealed: str, context: str) -> Any:
        version, key, nonce, body = sealed.split(".")
        if version != "v1":
            raise ValueError("Unknown encryption version")
        plain = AESGCM(self.keys.unwrap(unb64(key))).decrypt(
            unb64(nonce), unb64(body), context.encode()
        )
        return json.loads(plain)

    def blind_index(self, value: str) -> str:
        """A keyed fingerprint, to recognize a returning member ID without storing it."""
        clean = "".join(c for c in value.upper() if c.isalnum())
        return hmac.new(self._index, clean.encode(), hashlib.sha256).hexdigest()

    # --- approvals --------------------------------------------------------------------

    @staticmethod
    def canonical(value: Any) -> bytes:
        return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()

    def sign(self, value: Any) -> str:
        return b64(self._sign.sign(self.canonical(value)))

    @property
    def public_key(self) -> str:
        raw = serialization.Encoding.Raw, serialization.PublicFormat.Raw
        return b64(self._sign.public_key().public_bytes(*raw))

    def verify(self, value: Any, signature: str) -> bool:
        key = Ed25519PublicKey.from_public_bytes(unb64(self.public_key))
        try:
            key.verify(unb64(signature), self.canonical(value))
        except (InvalidSignature, ValueError):
            return False
        return True

    # --- links ------------------------------------------------------------------------

    def link_signature(self, name: str, expires: int) -> str:
        return b64(hmac.new(self._link, f"{name}|{expires}".encode(), hashlib.sha256).digest())

    def link_ok(self, name: str, expires: int, signature: str) -> bool:
        good = hmac.compare_digest(self.link_signature(name, expires).encode(), signature.encode())
        return good and expires > time.time()
