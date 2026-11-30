import uuid
from datetime import UTC, datetime
from typing import get_args

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps import current_user, is_admin, verified_user
from app.models import Org, Rating, User, VerificationDoc
from app.schemas.orgs import (
    MAX_DOC_BYTES,
    DocContentType,
    DocIn,
    DocOut,
    DocUploadOut,
    MeOut,
    OrgIn,
    OrgOut,
    RatingCommentOut,
    TrustOut,
)
from app.services.auth import AuthError, normalize_phone
from app.services.storage import confirm, presign_doc_upload
from app.services.trust import stats, top_tags

router = APIRouter(prefix="/orgs", tags=["orgs"])

MAX_DOCS_PER_ORG = 10


async def _docs(db: AsyncSession, org_id: uuid.UUID) -> list[VerificationDoc]:
    q = (
        select(VerificationDoc)
        .where(VerificationDoc.org_id == org_id, VerificationDoc.uploaded)
        .order_by(VerificationDoc.id)
    )
    return list((await db.scalars(q)).all())


@router.get("/me")
async def my_org(
    user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> MeOut:
    org = await db.get(Org, user.org_id) if user.org_id else None
    docs = await _docs(db, org.id) if org else []
    return MeOut(
        org=OrgOut.model_validate(org) if org else None,
        role=user.role,
        docs=[DocOut.model_validate(d) for d in docs],
        is_admin=is_admin(user),
    )


@router.post("", status_code=201)
async def create_org(
    body: OrgIn, user: User = Depends(verified_user), db: AsyncSession = Depends(get_session)
) -> OrgOut:
    # Lock the user row so two parallel creates can't both see org_id empty.
    await db.refresh(user, with_for_update=True)
    if user.org_id:
        raise HTTPException(409, "already_in_org")
    try:
        phone = normalize_phone(body.contact_phone)
        alt = normalize_phone(body.contact_phone_alt) if body.contact_phone_alt else None
    except AuthError as e:
        raise HTTPException(e.status, e.code) from e
    fields = body.model_dump() | {"contact_phone": phone, "contact_phone_alt": alt}
    org = Org(**fields)
    db.add(org)
    await db.flush()
    user.org_id, user.role = org.id, "manager"
    await db.commit()
    return OrgOut.model_validate(org)


async def _managed_org(user: User, db: AsyncSession) -> Org:
    # Locked so parallel uploads (any manager of the org) can't all pass the count check.
    org = await db.get(Org, user.org_id, with_for_update=True) if user.org_id else None
    if org is None:
        raise HTTPException(404, "no_org")
    if user.role != "manager":
        raise HTTPException(403, "manager_only")
    if org.verification_status == "suspended":
        raise HTTPException(403, "org_suspended")
    return org


@router.post("/me/docs", status_code=201)
async def add_doc(
    body: DocIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> DocUploadOut:
    org = await _managed_org(user, db)
    # Unconfirmed rows count too, so abandoned uploads can't be used to dodge the limit.
    count = await db.scalar(select(func.count()).where(VerificationDoc.org_id == org.id))
    if (count or 0) >= MAX_DOCS_PER_ORG:
        raise HTTPException(409, "too_many_docs")

    key = f"orgs/{org.id}/{uuid.uuid4()}"
    doc = VerificationDoc(
        org_id=org.id, kind=body.kind, storage_key=key, content_type=body.content_type
    )
    db.add(doc)
    await db.commit()
    return DocUploadOut(
        doc=DocOut.model_validate(doc),
        upload_url=presign_doc_upload(key, body.content_type, body.size),
    )


@router.post("/me/docs/{doc_id}/confirm")
async def confirm_doc(
    doc_id: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> DocOut:
    org = await _managed_org(user, db)
    doc = await db.get(VerificationDoc, doc_id)
    if doc is None or doc.org_id != org.id:
        raise HTTPException(404, "not_found")
    if not doc.uploaded:
        bucket = get_settings().r2_docs_bucket
        try:
            await confirm(bucket, doc.storage_key, MAX_DOC_BYTES, set(get_args(DocContentType)))
        except HTTPException:
            await db.delete(doc)  # the object is gone too; free the slot for a retry
            await db.commit()
            raise
        doc.uploaded = True
        if org.verification_status == "rejected":
            org.verification_status = (
                "pending"  # new documents put the org back in the review queue
            )
        await db.commit()
    return DocOut.model_validate(doc)


async def trust_out(db: AsyncSession, org_id: uuid.UUID, comments: bool) -> TrustOut:
    s = await stats(db, org_id, datetime.now(UTC))
    notes = None
    if comments:
        q = (
            select(Rating)
            .where(Rating.ratee_org_id == org_id)
            .order_by(Rating.created_at.desc())
            .limit(50)
        )
        notes = [RatingCommentOut.model_validate(r) for r in (await db.scalars(q)).all()]
    return TrustOut(**s, top_tags=await top_tags(db, org_id), comments=notes)


@router.get("/{org_id}/trust")
async def org_trust(
    org_id: uuid.UUID, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> TrustOut:
    """Aggregates for anyone signed in; comments only for admins and the rated org (PLAN T2)."""
    org = await db.get(Org, org_id)
    if org is None or org.verification_status != "approved":
        raise HTTPException(404, "not_found")
    return await trust_out(db, org_id, comments=is_admin(user) or user.org_id == org_id)
