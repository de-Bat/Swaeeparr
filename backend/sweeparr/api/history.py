from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from sweeparr.api.deps import get_db
from sweeparr.models import History

router = APIRouter(tags=["history"])


def _iso(dt) -> str | None:
    return None if dt is None else dt.isoformat() + "Z"


@router.get("/history")
async def history(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500, alias="pageSize"),
    source: str | None = None,
    db: Session = Depends(get_db),
) -> dict:
    count, query = select(func.count()).select_from(History), select(History)
    if source:
        count, query = count.where(History.source == source), query.where(History.source == source)
    total = db.scalar(count) or 0
    rows = db.scalars(
        query
        .order_by(History.at.desc(), History.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [
            {
                "id": r.id,
                "at": _iso(r.at),
                "titleName": r.title_name,
                "season": r.season,
                "sizeBytes": r.size_bytes,
                "serviceName": r.service_name,
                "actions": r.actions_json or [],
                "warnings": r.warnings_json or [],
                "source": r.source,
                "kind": r.kind,
            }
            for r in rows
        ],
        "total": total,
        "page": page,
        "pageSize": page_size,
    }
