import asyncio
from datetime import datetime
from functools import lru_cache
from typing import Any

import boto3  # type: ignore[import-untyped]
from botocore.config import Config  # type: ignore[import-untyped]
from botocore.exceptions import ClientError  # type: ignore[import-untyped]
from fastapi import HTTPException

from app.config import get_settings

UPLOAD_SECONDS = 600
VIEW_SECONDS = 300  # admin doc links expire fast; the bucket itself is private


@lru_cache
def _client() -> Any:
    s = get_settings()
    return boto3.client(
        "s3",
        endpoint_url=f"https://{s.r2_account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=s.r2_access_key_id,
        aws_secret_access_key=s.r2_secret_access_key,
        region_name="auto",
        config=Config(signature_version="s3v4"),
    )


def _put_params(bucket: str, key: str, content_type: str, size: int | None) -> dict[str, Any]:
    params: dict[str, Any] = {"Bucket": bucket, "Key": key, "ContentType": content_type}
    if size is not None:  # signed, so the PUT must send exactly this many bytes
        params["ContentLength"] = size
    return params


def presign_doc_upload(key: str, content_type: str, size: int | None = None) -> str:
    # Presigned PUT can't cap size by itself (R2 has no POST policy): pass the declared `size`,
    # then call `confirm` before trusting the key.
    params = _put_params(get_settings().r2_docs_bucket, key, content_type, size)
    return str(
        _client().generate_presigned_url("put_object", Params=params, ExpiresIn=UPLOAD_SECONDS)
    )


def presign_doc_view(key: str) -> str:
    params = {"Bucket": get_settings().r2_docs_bucket, "Key": key}
    return str(
        _client().generate_presigned_url("get_object", Params=params, ExpiresIn=VIEW_SECONDS)
    )


def presign_photo_upload(key: str, content_type: str, size: int | None = None) -> str:
    # Same as docs: declare `size`, then `confirm`. The client compresses to ~200 KB first.
    params = _put_params(get_settings().r2_photos_bucket, key, content_type, size)
    return str(
        _client().generate_presigned_url("put_object", Params=params, ExpiresIn=UPLOAD_SECONDS)
    )


def photo_url(key: str) -> str:
    return f"{get_settings().photos_public_url.rstrip('/')}/{key}"


async def confirm(bucket: str, key: str, max_bytes: int, types: set[str]) -> None:
    """Check an uploaded object really is what was declared. Otherwise delete it and raise 400
    `upload_invalid` (also when it's missing)."""

    def check() -> bool:
        c = _client()
        try:
            head = c.head_object(Bucket=bucket, Key=key)
        except ClientError:
            return False
        if head["ContentLength"] <= max_bytes and head.get("ContentType") in types:
            return True
        c.delete_object(Bucket=bucket, Key=key)
        return False

    if not await asyncio.to_thread(check):
        raise HTTPException(400, "upload_invalid")


def list_objects(bucket: str, prefix: str) -> list[tuple[str, datetime]]:
    """(key, last_modified) of every object under `prefix`. Blocking: run in a thread."""
    pages = _client().get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix)
    return [(o["Key"], o["LastModified"]) for page in pages for o in page.get("Contents", [])]


def delete_objects(bucket: str, keys: list[str]) -> None:
    """Blocking: run in a thread."""
    for i in range(0, len(keys), 1000):  # S3/R2 batch limit
        chunk = [{"Key": k} for k in keys[i : i + 1000]]
        _client().delete_objects(Bucket=bucket, Delete={"Objects": chunk, "Quiet": True})
