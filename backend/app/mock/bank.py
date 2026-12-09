"""에스크로 은행(목). 코어뱅킹 원장의 예금 ↔ 원화 예금토큰 mint/burn. 실제 돈은 없다."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from web3 import Web3

from ..db import LedgerEntry, get_db
from .common import enqueue, require_admin

router = APIRouter(prefix="/mock/bank", tags=["은행(목)"])
ADDR = r"^0x[0-9a-fA-F]{40}$"


class AmountIn(BaseModel):
    address: str = Field(pattern=ADDR)
    amount: int = Field(gt=0, le=10_000_000_000, description="원")


def _balance(db: Session, address: str) -> int:
    return int(db.scalar(select(func.coalesce(func.sum(LedgerEntry.delta), 0)).where(LedgerEntry.address == address)))


@router.post("/deposit", dependencies=[Depends(require_admin)], summary="예금 입금 → 토큰 발행(mint)")
def deposit(body: AmountIn, db: Session = Depends(get_db)):
    addr = Web3.to_checksum_address(body.address)
    db.add(LedgerEntry(address=addr, delta=body.amount, kind="DEPOSIT"))
    enqueue(db, "bank", "MINT", {"type": "Mint", "to": addr, "amount": body.amount})
    db.commit()
    return {"address": addr, "ledgerBalance": _balance(db, addr)}


@router.post("/withdraw", dependencies=[Depends(require_admin)], summary="토큰 상환 → 예금 출금(burn)")
def withdraw(body: AmountIn, db: Session = Depends(get_db)):
    """은행이 보유자 동의 없이 몰수하지 못하도록, 보유자가 은행에 allowance 를 줘야 소각된다(컨트랙트 규칙)."""
    addr = Web3.to_checksum_address(body.address)
    if _balance(db, addr) < body.amount:
        raise HTTPException(400, "원장 잔액이 부족합니다")
    db.add(LedgerEntry(address=addr, delta=-body.amount, kind="WITHDRAW"))
    enqueue(db, "bank", "BURN", {"type": "Burn", "from": addr, "amount": body.amount})
    db.commit()
    return {"address": addr, "ledgerBalance": _balance(db, addr)}


@router.get("/accounts/{address}", summary="원장 잔액")
def account(address: str, db: Session = Depends(get_db)):
    addr = Web3.to_checksum_address(address)
    return {"address": addr, "ledgerBalance": _balance(db, addr)}


@router.get("/ledger", summary="원장 내역")
def ledger(db: Session = Depends(get_db)):
    rows = db.scalars(select(LedgerEntry).order_by(LedgerEntry.id.desc()).limit(100))
    return [{"address": r.address, "delta": r.delta, "kind": r.kind, "at": r.created_at.isoformat()} for r in rows]
