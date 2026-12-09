"""HUG(목). 보증 가능 여부, 보증 승인/거절, 대위변제."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from web3 import Web3

from ..db import GuaranteeRecord, get_db
from ..rights import hx, property_id
from .common import enqueue, require_admin
from eth_utils import keccak

router = APIRouter(prefix="/mock/hug", tags=["HUG(목)"])
ADDR = r"^0x[0-9a-fA-F]{40}$"


class EligibilityIn(BaseModel):
    registry_no: str
    eligible: bool = True


class GuaranteeIn(BaseModel):
    escrow_address: str = Field(pattern=ADDR)
    approve: bool = True
    cert_no: str = Field("DEMO-CERT-0001", max_length=64, description="보증서 번호(가상)")


class SubrogateIn(BaseModel):
    escrow_address: str = Field(pattern=ADDR)


@router.post("/eligibility", dependencies=[Depends(require_admin)], summary="보증 가능 여부 기록")
def eligibility(body: EligibilityIn, db: Session = Depends(get_db)):
    enqueue(db, "hug", "ELIGIBILITY", {"type": "Eligibility", "propertyId": hx(property_id(body.registry_no)), "eligible": body.eligible})
    db.commit()
    return {"registryNo": body.registry_no, "eligible": body.eligible}


@router.post("/guarantee", dependencies=[Depends(require_admin)], summary="보증 승인/거절")
def guarantee(body: GuaranteeIn, db: Session = Depends(get_db)):
    esc = Web3.to_checksum_address(body.escrow_address)
    cert_hash = hx(keccak(text=body.cert_no))
    db.add(GuaranteeRecord(escrow=esc, decision="approved" if body.approve else "rejected", cert_no=body.cert_no, cert_hash=cert_hash))
    kind = "GUARANTEE_APPROVE" if body.approve else "GUARANTEE_REJECT"
    enqueue(db, "hug", kind, {"type": kind, "escrow": esc, "certHash": cert_hash})
    db.commit()
    return {"escrow": esc, "decision": "approved" if body.approve else "rejected", "certHash": cert_hash}


@router.post("/subrogate", dependencies=[Depends(require_admin)], summary="대위변제 실행(만기+유예 후)")
def subrogate(body: SubrogateIn, db: Session = Depends(get_db)):
    esc = Web3.to_checksum_address(body.escrow_address)
    enqueue(db, "hug", "SUBROGATE", {"type": "Subrogate", "escrow": esc})
    db.commit()
    return {"escrow": esc, "queued": True}


@router.get("/guarantees", summary="보증 기록")
def list_guarantees(db: Session = Depends(get_db)):
    return [{"escrow": g.escrow, "decision": g.decision, "certNo": g.cert_no} for g in db.scalars(select(GuaranteeRecord))]
