from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from sweeparr.api.deps import get_db
from sweeparr.domain import Verdict
from sweeparr.models import Unit

router = APIRouter(tags=["widget"])


@router.get("/widget")
async def widget(db: Session = Depends(get_db)) -> dict:
    def totals(verdict: Verdict) -> tuple[int, int]:
        size, count = db.execute(
            select(func.coalesce(func.sum(Unit.size_bytes), 0), func.count()).where(
                Unit.verdict == verdict.value
            )
        ).one()
        return int(size), int(count)

    remove_bytes, remove_count = totals(Verdict.REMOVE)
    likely_bytes, likely_count = totals(Verdict.LIKELY)
    return {
        "reclaimableBytes": remove_bytes,
        "likelyBytes": likely_bytes,
        "removeCount": remove_count,
        "likelyCount": likely_count,
    }
