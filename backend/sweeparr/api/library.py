from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from sweeparr.api.candidates import load_units, parse_verdicts, services_map, unit_view
from sweeparr.api.deps import get_db

router = APIRouter(tags=["library"])


@router.get("/library")
async def library(q: str = "", verdict: str = "", db: Session = Depends(get_db)) -> list[dict]:
    """Every scanned unit, including KEEP and NOT_CANDIDATE."""
    wanted = parse_verdicts(verdict)
    needle = q.strip().casefold()
    services = services_map(db)
    rows = [
        (t.name.casefold(), u.season or 0, unit_view(u, t, services))
        for u, t in load_units(db)
        if (not wanted or u.verdict in wanted) and needle in t.name.casefold()
    ]
    rows.sort(key=lambda r: r[:2])
    return [r[2] for r in rows]
