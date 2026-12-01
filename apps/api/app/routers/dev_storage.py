"""Dev only (mounted when storage.local_mode()): stands in for R2's presigned PUT and public GET."""

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from app.services.storage import local_path

router = APIRouter(prefix="/dev-storage", tags=["dev"])

MAX_BYTES = 10 * 1024 * 1024  # confirm() applies the real per-kind limit


def _path(bucket: str, key: str) -> Path:
    p = local_path(bucket, key)
    if p is None:
        raise HTTPException(400, "upload_invalid")
    return p


@router.put("/{bucket}/{key:path}")
async def put(bucket: str, key: str, request: Request) -> None:
    body = await request.body()
    if len(body) > MAX_BYTES:
        raise HTTPException(413, "upload_invalid")
    p = _path(bucket, key)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(body)
    ct = request.headers.get("content-type", "application/octet-stream")
    p.with_name(p.name + ".type").write_text(ct)


@router.get("/{bucket}/{key:path}")
async def get(bucket: str, key: str) -> FileResponse:
    p = _path(bucket, key)
    if not p.is_file() or p.suffix == ".type":
        raise HTTPException(404, "not_found")
    return FileResponse(p, media_type=p.with_name(p.name + ".type").read_text())
