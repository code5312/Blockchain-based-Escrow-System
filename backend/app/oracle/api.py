"""어댑터 상태 조회 API (모니터링용)."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..chain import get_chain
from ..config import get_settings
from ..db import Alert, Outbox, get_db, meta_get

router = APIRouter(prefix="/api/oracle", tags=["오라클 어댑터"])


@router.get("/status", summary="Heartbeat·대기열 상태")
def status(db: Session = Depends(get_db)):
    chain = get_chain()
    now = chain.now()
    reg = chain.registry
    out = {}
    for role in ("registry_oracle", "tax_oracle"):
        addr = chain.address(role)
        last = reg.functions.lastBeat(addr).call()
        out[role] = {
            "address": addr,
            "lastBeatOnChain": last,
            "ageSeconds": (now - last) if last else None,
            "lastLocal": meta_get(db, f"heartbeat:{role}") or None,
            "lastOk": meta_get(db, f"heartbeat_ok:{role}") == "1",
        }
    counts = dict(db.execute(select(Outbox.status, func.count()).group_by(Outbox.status)).all())
    return {
        "isFresh": reg.functions.isFresh().call(),
        "heartbeatTtl": reg.functions.heartbeatTtl().call(),
        "submitMode": get_settings().oracle_submit_mode,
        "oracles": out,
        "outbox": {"pending": counts.get("pending", 0), "sent": counts.get("sent", 0), "failed": counts.get("failed", 0)},
    }


@router.get("/outbox", summary="오라클 메시지 내역(서명 포함)")
def outbox(limit: int = 50, db: Session = Depends(get_db)):
    rows = db.scalars(select(Outbox).order_by(Outbox.id.desc()).limit(min(limit, 200)))
    return [
        {"id": r.id, "institution": r.institution, "kind": r.kind, "status": r.status, "attempts": r.attempts,
         "txHash": r.tx_hash or None, "error": r.error or None, "message": r.message or r.payload,
         "createdAt": r.created_at.isoformat()}
        for r in rows
    ]


@router.get("/alerts", summary="알림 로그")
def alerts(limit: int = 50, db: Session = Depends(get_db)):
    rows = db.scalars(select(Alert).order_by(Alert.id.desc()).limit(min(limit, 200)))
    return [{"id": a.id, "level": a.level, "source": a.source, "message": a.message, "at": a.created_at.isoformat()} for a in rows]
