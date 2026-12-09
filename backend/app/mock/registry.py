"""등기소(목). 가상 매물의 권리관계를 관리하고, 변경을 outbox 로 내보낸다. 실제 등기 데이터는 쓰지 않는다."""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Literal

from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import Encumbrance, Property, get_db, utcnow
from ..rights import KIND_CODES, Enc, compute_rights_hash, hx, owner_id_hash, property_id, senior_debt
from .common import enqueue, require_admin

router = APIRouter(prefix="/mock/registry", tags=["등기소(목)"])

Kind = Literal["MORTGAGE", "SEIZURE", "INJUNCTION", "LEASE_REGISTRATION"]


class PropertyIn(BaseModel):
    registry_no: str = Field(examples=["1101-2026-000001"], min_length=3, max_length=64)
    address: str = Field(examples=["서울특별시 가상구 데모로 1 (가상 주소)"], max_length=200)
    owner_id: str = Field(examples=["DEMO-OWNER-001"], description="가상 소유자 식별자(실제 주민등록번호 금지)", max_length=64)


class EncumbranceIn(BaseModel):
    kind: Kind = "MORTGAGE"
    max_amount: int = Field(gt=0, description="채권최고액(원)")
    creditor: str = Field("가상저축은행", max_length=100)


class TransferIn(BaseModel):
    new_owner_id: str = Field(max_length=64)


def active_encs(p: Property) -> list[Enc]:
    return [Enc(e.kind, e.max_amount, e.receipt_no) for e in p.encumbrances if e.active]


def snapshot(p: Property) -> dict[str, Any]:
    secret = get_settings().owner_hmac_secret.get_secret_value()
    encs = active_encs(p)
    oh = owner_id_hash(secret, p.owner_id)
    rh = compute_rights_hash(p.registry_no, oh, p.last_receipt_no, encs)
    return {
        "registryNo": p.registry_no,
        "propertyId": hx(property_id(p.registry_no)),
        "ownerIdHash": hx(oh),
        "lastReceiptNo": p.last_receipt_no,
        "encumbrances": [{"kind": e.kind, "maxAmount": e.max_amount, "receiptNo": e.receipt_no} for e in sorted(encs, key=lambda x: x.receipt_no)],
        "seniorDebt": senior_debt(encs),
        "rightsHash": hx(rh),
    }


def _message(p: Property, kind: str) -> dict[str, Any]:
    """설계서 8.5 메시지 형식. 서명은 어댑터가 붙인다."""
    s = snapshot(p)
    return {
        "type": "PropertyRegistration" if kind == "REGISTER" else "RightsUpdate",
        "propertyId": s["propertyId"],
        "registryNo": s["registryNo"],
        "receiptNo": s["lastReceiptNo"],
        "receivedAt": utcnow().astimezone(timezone.utc).isoformat(),
        "encumbrances": s["encumbrances"],
        "seniorDebt": s["seniorDebt"],
        "rightsHash": s["rightsHash"],
    }


def _get(db: Session, registry_no: str) -> Property:
    p = db.get(Property, registry_no)
    if not p:
        raise HTTPException(404, "등기 고유번호를 찾을 수 없습니다")
    return p


def _bump(db: Session, p: Property) -> int:
    """등기는 '접수 시점'에 반영한다(설계서 8.5). 접수번호는 단조 증가."""
    p.last_receipt_no += 1
    return p.last_receipt_no


@router.post("/properties", dependencies=[Depends(require_admin)], summary="가상 매물 등록(등기부 개설)")
def create_property(body: PropertyIn, db: Session = Depends(get_db)):
    if db.get(Property, body.registry_no):
        raise HTTPException(409, "이미 존재하는 등기 고유번호입니다")
    p = Property(registry_no=body.registry_no, address=body.address, owner_id=body.owner_id, last_receipt_no=1)
    db.add(p)
    db.flush()
    db.refresh(p)
    enqueue(db, "registry", "REGISTER", _message(p, "REGISTER"))
    db.commit()
    return snapshot(p)


@router.get("/properties", summary="매물 목록")
def list_properties(db: Session = Depends(get_db)):
    return [{"registryNo": p.registry_no, "address": p.address, "lastReceiptNo": p.last_receipt_no}
            for p in db.scalars(select(Property).order_by(Property.created_at))]


@router.get("/properties/{registry_no}", summary="등기부 현황")
def get_property(registry_no: str, db: Session = Depends(get_db)):
    p = _get(db, registry_no)
    return {"address": p.address, **snapshot(p)}


@router.post("/properties/{registry_no}/encumbrances", dependencies=[Depends(require_admin)], summary="근저당·가압류 등 설정(접수)")
def add_encumbrance(registry_no: str, body: EncumbranceIn, db: Session = Depends(get_db)):
    p = _get(db, registry_no)
    no = _bump(db, p)
    db.add(Encumbrance(registry_no=registry_no, kind=body.kind, max_amount=body.max_amount, receipt_no=no, creditor=body.creditor))
    db.flush()
    db.refresh(p)
    enqueue(db, "registry", "RIGHTS_UPDATE", _message(p, "RIGHTS_UPDATE"))
    db.commit()
    return snapshot(p)


@router.post("/properties/{registry_no}/encumbrances/{receipt_no}/cancel", dependencies=[Depends(require_admin)], summary="말소 접수")
def cancel_encumbrance(registry_no: str, receipt_no: int, db: Session = Depends(get_db)):
    p = _get(db, registry_no)
    e = next((x for x in p.encumbrances if x.receipt_no == receipt_no and x.active), None)
    if not e:
        raise HTTPException(404, "해당 접수번호의 유효한 권리가 없습니다")
    e.active = False
    _bump(db, p)
    db.flush()
    db.refresh(p)
    enqueue(db, "registry", "RIGHTS_UPDATE", _message(p, "RIGHTS_UPDATE"))
    db.commit()
    return snapshot(p)


@router.post("/properties/{registry_no}/transfer", dependencies=[Depends(require_admin)], summary="소유권 이전 접수")
def transfer_owner(registry_no: str, body: TransferIn, db: Session = Depends(get_db)):
    p = _get(db, registry_no)
    p.owner_id = body.new_owner_id
    _bump(db, p)
    db.flush()
    db.refresh(p)
    enqueue(db, "registry", "RIGHTS_UPDATE", _message(p, "RIGHTS_UPDATE"))
    db.commit()
    return snapshot(p)


@router.get("/properties/{registry_no}/certificate", summary="등기부 열람본(공개 검증용, 등기소 서명 포함)")
def certificate(registry_no: str, db: Session = Depends(get_db)):
    """임차인이 직접 rightsHash 를 재계산할 수 있는 원자료. ownerIdHash 는 HMAC 이라 임차인이 재계산할 수 없으므로
    등기소가 값을 제공하고 서명한다(CHANGES 3절). 서명자는 체인의 registryOracle 과 같아야 한다."""
    p = _get(db, registry_no)
    s = snapshot(p)
    out: dict[str, Any] = {**s, "issuedAt": int(time.time())}
    settings = get_settings()
    if settings.registry_oracle_private_key:
        msg = encode_defunct(hexstr=s["rightsHash"])
        sig = Account.sign_message(msg, settings.key_for("registry_oracle")).signature.hex()
        out["registrySignature"] = "0x" + sig.removeprefix("0x")
        out["registrySigner"] = Account.from_key(settings.key_for("registry_oracle")).address
    return out
