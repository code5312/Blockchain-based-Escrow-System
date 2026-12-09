"""데모 시나리오 API. 실행(POST)은 관리자 토큰이 필요하고 조회(GET)는 공개."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..chain import get_chain
from ..db import DemoRun, get_db
from ..mock.common import require_admin
from . import runner

router = APIRouter(prefix="/api/demo", tags=["데모 시나리오"])


class RunIn(BaseModel):
    scenario: str = "B"
    mode: str = "auto"


class NextIn(BaseModel):
    count: int = 1


@router.get("/config", summary="데모 역할 주소(공개 주소만)와 시나리오 목록")
def config():
    c = get_chain()
    return {
        "scenarios": [{"id": k, "title": runner.TITLES[k], "steps": len(v)} for k, v in runner.SCENARIOS.items()],
        "roles": {r: c.address(r) for r in ("tenant", "landlord", "broker", "hug") if _has_key(r)},
        "deposit": runner.DEPOSIT, "chainId": c.chain_id,
        "timing": {k: c.deployment.get(k) for k in ("signWindow", "refundGrace", "subrogationGrace", "heartbeatTtl")},
    }


def _has_key(role: str) -> bool:
    try:
        get_chain().account(role)
        return True
    except Exception:  # noqa: BLE001
        return False


@router.post("/runs", dependencies=[Depends(require_admin)], summary="시나리오 실행 시작(auto: 끝까지, step: 한 단계씩)")
def create(body: RunIn):
    if runner.is_busy():
        raise HTTPException(409, "다른 시나리오가 실행 중입니다")
    try:
        rid = runner.create_run(body.scenario.upper(), body.mode)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if body.mode == "auto":
        runner.start(rid, None)
    return {"id": rid}


@router.post("/runs/{run_id}/next", dependencies=[Depends(require_admin)], summary="step 모드: 다음 단계(들) 실행")
def next_step(run_id: str, body: NextIn | None = None, db: Session = Depends(get_db)):
    run = db.get(DemoRun, run_id)
    if not run:
        raise HTTPException(404, "실행을 찾을 수 없습니다")
    if run.status in ("done", "failed"):
        raise HTTPException(409, f"이미 {run.status} 상태입니다")
    if not runner.start(run_id, max(1, (body.count if body else 1))):
        raise HTTPException(409, "다른 시나리오(또는 이 실행)가 진행 중입니다")
    return {"id": run_id, "started": True}


@router.get("/runs", summary="최근 실행 목록")
def list_runs(db: Session = Depends(get_db)):
    rows = db.scalars(select(DemoRun).order_by(DemoRun.created_at.desc()).limit(20))
    return [runner.view(r, with_snapshot=False) for r in rows]


@router.get("/runs/{run_id}", summary="실행 상태 + 체인 실측 스냅샷(잔액·상태·권리 해시)")
def get_run(run_id: str, db: Session = Depends(get_db)):
    busy = runner.is_busy()  # DB 를 읽기 전에 먼저(경쟁 상태 방지, view 주석 참고)
    db.expire_all()
    run = db.get(DemoRun, run_id)
    if not run:
        raise HTTPException(404, "실행을 찾을 수 없습니다")
    return runner.view(run, busy=busy)
