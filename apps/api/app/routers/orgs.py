import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import current_user, is_admin
from app.models import Org, User, VerificationDoc
from app.schemas.orgs import DocIn, DocOut, DocUploadOut, MeOut, OrgIn, OrgOut
from app.services.storage import presign_doc_upload

router = APIRouter(prefix="/orgs", tags=["orgs"])

MAX_DOCS_PER_ORG = 10


async def _docs(db: AsyncSession, org_id: uuid.UUID) -> list[VerificationDoc]:
    q = select(VerificationDoc).where(VerificationDoc.org_id == org_id).order_by(VerificationDoc.id)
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
    body: OrgIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> OrgOut:
    if user.org_id:
        raise HTTPException(409, "already_in_org")
    org = Org(**body.model_dump())
    db.add(org)
    await db.flush()
    user.org_id, user.role = org.id, "manager"
    await db.commit()
    return OrgOut.model_validate(org)


@router.post("/me/docs", status_code=201)
async def add_doc(
    body: DocIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)
) -> DocUploadOut:
    org = await db.get(Org, user.org_id) if user.org_id else None
    if org is None:
        raise HTTPException(404, "no_org")
    if user.role != "manager":
        raise HTTPException(403, "manager_only")
    if org.verification_status == "suspended":
        raise HTTPException(403, "org_suspended")
    count = await db.scalar(select(func.count()).where(VerificationDoc.org_id == org.id))
    if (count or 0) >= MAX_DOCS_PER_ORG:
        raise HTTPException(409, "too_many_docs")

    # shortcut: the row exists before the upload finishes; the admin viewer shows a broken link
    # if the PUT never happened. Add a confirm step if that confuses admins.
    key = f"orgs/{org.id}/{uuid.uuid4()}"
    doc = VerificationDoc(
        org_id=org.id, kind=body.kind, storage_key=key, content_type=body.content_type
    )
    db.add(doc)
    if org.verification_status == "rejected":
        org.verification_status = "pending"  # new documents put the org back in the review queue
    await db.commit()
    return DocUploadOut(
        doc=DocOut.model_validate(doc), upload_url=presign_doc_upload(key, body.content_type)
    )
