"""국세청(목). 임대인 체납 여부."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from web3 import Web3

from ..db import Taxpayer, get_db, utcnow
from .common import enqueue, next_counter, require_admin

router = APIRouter(prefix="/mock/tax", tags=["국세청(목)"])


class ArrearsIn(BaseModel):
    landlord_address: str = Field(pattern=r"^0x[0-9a-fA-F]{40}$")
    arrears: bool = True


@router.post("/arrears", dependencies=[Depends(require_admin)], summary="체납 등록/해제")
def set_arrears(body: ArrearsIn, db: Session = Depends(get_db)):
    addr = Web3.to_checksum_address(body.landlord_address)
    t = db.get(Taxpayer, addr) or Taxpayer(address=addr)
    t.arrears = body.arrears
    t.updated_at = utcnow()
    db.add(t)
    # nonce 는 적재 시점에 단조 증가로 부여한다(설계서 8.5: receiptNo 가 없는 입력은 nonce)
    nonce = next_counter(db, "tax_nonce")
    enqueue(db, "tax", "TAX", {"type": "TaxUpdate", "landlord": addr, "arrears": body.arrears, "nonce": nonce})
    db.commit()
    return {"landlord": addr, "arrears": t.arrears, "nonce": nonce}


@router.get("/arrears", summary="체납 현황")
def list_arrears(db: Session = Depends(get_db)):
    return [{"landlord": t.address, "arrears": t.arrears} for t in db.scalars(select(Taxpayer))]
