from functools import lru_cache
from typing import Any

import boto3  # type: ignore[import-untyped]
from botocore.config import Config  # type: ignore[import-untyped]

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


def presign_doc_upload(key: str, content_type: str) -> str:
    # shortcut: presigned PUT can't cap file size (R2 has no POST policy). Uploads are limited to
    # signed-in org managers and 10 docs per org; add a size check job if abused.
    params = {"Bucket": get_settings().r2_docs_bucket, "Key": key, "ContentType": content_type}
    return str(
        _client().generate_presigned_url("put_object", Params=params, ExpiresIn=UPLOAD_SECONDS)
    )


def presign_doc_view(key: str) -> str:
    params = {"Bucket": get_settings().r2_docs_bucket, "Key": key}
    return str(
        _client().generate_presigned_url("get_object", Params=params, ExpiresIn=VIEW_SECONDS)
    )
