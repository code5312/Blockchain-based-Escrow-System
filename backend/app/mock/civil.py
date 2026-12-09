"""주민센터(목). 전입신고·확정일자와 전출 기록. 대항력은 다음 날 0시에 생긴다(설계서 2.1)."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from web3 import Web3

from ..config import get_settings
from ..db import MoveIn, get_db
from .common import enqueue, require_admin

router = APIRouter(prefix="/mock/civil", tags=["주민센터(목)"])
KST = timezone(timedelta(hours=9))
ADDR = r"^0x[0-9a-fA-F]{40}$"


def opposable_at(moved_in: datetime) -> int:
    """전입일 다음 날 00:00(KST) = 설계서의 B+1일 00:00. demo 모드에서는 전입 후 N초(시연용)."""
    s = get_settings()
    if s.opposability_mode == "demo":
        return int(moved_in.timestamp()) + s.demo_opposability_delay_seconds
    local = moved_in.astimezone(KST)
    next_midnight = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(next_midnight.timestamp())


class MoveInIn(BaseModel):
    escrow_address: str = Field(pattern=ADDR)
    tenant_address: str = Field(pattern=ADDR)
    moved_in_at: datetime | None = Field(None, description="생략하면 지금(시연용)")


class MoveOutIn(BaseModel):
    escrow_address: str = Field(pattern=ADDR)


@router.post("/move-in", dependencies=[Depends(require_admin)], summary="전입신고+확정일자 → 대항력 발생 시각 기록")
def move_in(body: MoveInIn, db: Session = Depends(get_db)):
    at = body.moved_in_at or datetime.now(timezone.utc)
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    esc = Web3.to_checksum_address(body.escrow_address)
    eff = opposable_at(at)
    row = MoveIn(escrow=esc, tenant=Web3.to_checksum_address(body.tenant_address), moved_in_at=at, opposable_at=eff)
    db.add(row)
    enqueue(db, "civil", "OPPOSABILITY", {"type": "Opposability", "escrow": esc, "effectiveAt": eff})
    db.commit()
    return {"escrow": esc, "movedInAt": at.isoformat(), "opposableAt": eff, "mode": get_settings().opposability_mode}


@router.post("/move-out", dependencies=[Depends(require_admin)], summary="전출 기록")
def move_out(body: MoveOutIn, db: Session = Depends(get_db)):
    esc = Web3.to_checksum_address(body.escrow_address)
    # 컨트랙트는 at <= block.timestamp 를 요구한다. 블록 시각이 벽시계보다 늦을 수 있어 여유를 둔다.
    at = int(time.time()) - 30
    for m in db.scalars(select(MoveIn).where(MoveIn.escrow == esc, MoveIn.moved_out_at.is_(None))):
        m.moved_out_at = datetime.now(timezone.utc)
    enqueue(db, "civil", "MOVE_OUT", {"type": "MoveOut", "escrow": esc, "at": at})
    db.commit()
    return {"escrow": esc, "movedOutAt": at}


@router.get("/move-ins", summary="전입 기록")
def list_move_ins(db: Session = Depends(get_db)):
    return [{"escrow": m.escrow, "tenant": m.tenant, "opposableAt": m.opposable_at} for m in db.scalars(select(MoveIn))]
