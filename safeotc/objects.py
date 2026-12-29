"""Object storage with signed links. Callers get a link, never the bytes."""

from __future__ import annotations

import re
import secrets
import time
from pathlib import Path
from typing import Protocol

from safeotc.config import Settings
from safeotc.crypto import Crypto

LINK_SECONDS = 900


class ObjectStore(Protocol):
    def put(self, data: bytes, extension: str, content_type: str) -> str: ...
    def link(self, name: str) -> str: ...
    def read(self, name: str) -> bytes: ...


class LocalObjects:
    """Encrypted files on disk, served by the API's ``/files`` route."""

    def __init__(self, settings: Settings, crypto: Crypto) -> None:
        self._dir, self._crypto, self._url = (
            settings.data_dir / "files",
            crypto,
            settings.public_url,
        )
        self._dir.mkdir(parents=True, exist_ok=True)

    def _path(self, name: str) -> Path:
        if not re.fullmatch(r"[a-f0-9]{32}\.(?:png|pdf|zip)", name):
            raise FileNotFoundError(name)
        return self._dir / f"{name}.sealed"

    def put(self, data: bytes, extension: str, content_type: str) -> str:
        name = f"{secrets.token_hex(16)}.{extension}"
        self._path(name).write_text(self._crypto.seal(data.hex(), f"file:{name}"), "ascii")
        return name

    def read(self, name: str) -> bytes:
        return bytes.fromhex(self._crypto.open(self._path(name).read_text("ascii"), f"file:{name}"))

    def link(self, name: str) -> str:
        expires = int(time.time()) + LINK_SECONDS
        signature = self._crypto.link_signature(name, expires)
        return f"{self._url}/files/{name}?expires={expires}&signature={signature}"


class GcsObjects:
    """Needs a service account that can sign (roles/iam.serviceAccountTokenCreator)."""

    def __init__(self, bucket: str) -> None:
        from google.cloud import storage

        self._bucket = storage.Client().bucket(bucket)

    def put(self, data: bytes, extension: str, content_type: str) -> str:
        name = f"{secrets.token_hex(16)}.{extension}"
        self._bucket.blob(name).upload_from_string(data, content_type=content_type)
        return name

    def read(self, name: str) -> bytes:
        return self._bucket.blob(name).download_as_bytes()

    def link(self, name: str) -> str:
        import google.auth
        from google.auth.transport.requests import Request

        # Cloud Run has no private key file, so Google signs with the service account instead.
        login, _ = google.auth.default()
        login.refresh(Request())
        return self._bucket.blob(name).generate_signed_url(
            version="v4",
            expiration=LINK_SECONDS,
            service_account_email=login.service_account_email,
            access_token=login.token,
        )


class S3Objects:
    def __init__(self, bucket: str) -> None:
        import boto3

        self._bucket, self._s3 = bucket, boto3.client("s3")

    def put(self, data: bytes, extension: str, content_type: str) -> str:
        name = f"{secrets.token_hex(16)}.{extension}"
        self._s3.put_object(
            Bucket=self._bucket,
            Key=name,
            Body=data,
            ContentType=content_type,
            ServerSideEncryption="aws:kms",
        )
        return name

    def read(self, name: str) -> bytes:
        return self._s3.get_object(Bucket=self._bucket, Key=name)["Body"].read()

    def link(self, name: str) -> str:
        return self._s3.generate_presigned_url(
            "get_object", Params={"Bucket": self._bucket, "Key": name}, ExpiresIn=LINK_SECONDS
        )


class AzureObjects:
    """``target`` is ``https://<account>.blob.core.windows.net/<container>``."""

    def __init__(self, target: str) -> None:
        from azure.identity import DefaultAzureCredential
        from azure.storage.blob import BlobServiceClient

        self._account_url, self._container = target.rsplit("/", 1)
        self._service = BlobServiceClient(self._account_url, credential=DefaultAzureCredential())

    def put(self, data: bytes, extension: str, content_type: str) -> str:
        from azure.storage.blob import ContentSettings

        name = f"{secrets.token_hex(16)}.{extension}"
        blob = self._service.get_blob_client(self._container, name)
        blob.upload_blob(data, content_settings=ContentSettings(content_type=content_type))
        return name

    def read(self, name: str) -> bytes:
        return self._service.get_blob_client(self._container, name).download_blob().readall()

    def link(self, name: str) -> str:
        from datetime import UTC, datetime, timedelta

        from azure.storage.blob import BlobSasPermissions, generate_blob_sas

        start, end = datetime.now(UTC), datetime.now(UTC) + timedelta(seconds=LINK_SECONDS)
        sas = generate_blob_sas(
            account_name=self._service.account_name,
            container_name=self._container,
            blob_name=name,
            user_delegation_key=self._service.get_user_delegation_key(start, end),
            permission=BlobSasPermissions(read=True),
            expiry=end,
        )
        return f"{self._account_url}/{self._container}/{name}?{sas}"


def open_store(settings: Settings, crypto: Crypto) -> ObjectStore:
    import os

    kind, _, target = os.environ.get("SAFEOTC_OBJECTS", "local").partition(":")
    if kind == "local":
        return LocalObjects(settings, crypto)
    return {"gs": GcsObjects, "s3": S3Objects, "azure": AzureObjects}[kind](target.lstrip("/"))
