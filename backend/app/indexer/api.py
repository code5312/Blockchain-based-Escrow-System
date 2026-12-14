"""인덱서 조회 API: 계약별 타임라인, 매물별 권리 이력, 사용자별 알림."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session
from web3 import Web3

from ..chain import get_chain
from ..db import EscrowIndex, IndexedEvent, get_db
from ..rights import hx, property_id
from .core import Indexer
from .timeline import Labels, derive_state, event_view

router = APIRouter(prefix="/api", tags=["인덱서"])


def _labels(esc: EscrowIndex | None = None) -> Labels:
    chain = get_chain()
    try:
        relayer = chain.address("deployer")  # 서버가 오라클 서명·누구나 호출 가능한 함수를 대신 제출하는 지갑
    except RuntimeError:
        relayer = None
    return Labels(chain.deployment, esc, relayer)

# 임차인·임대인에게 알릴 가치가 있는 이벤트
NOTIFY = {"RightsChanged", "TaxArrearsSet", "GuaranteeApproved", "GuaranteeRejected", "OpposabilityConfirmed", "Released",
          "Refunded", "Closed", "Subrogated", "Expired", "ContractCancelled", "LeaseAssumed", "MoveOutRecorded",
          "EndDateChanged", "RenewalReleased", "ReturnDeposited", "EscrowCreated", "Deposited"}


def _addr(a: str) -> str:
    try:
        return Web3.to_checksum_address(a)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, "주소 형식이 올바르지 않습니다") from e


def _escrow(db: Session, address: str) -> EscrowIndex:
    esc = db.get(EscrowIndex, _addr(address))
    if not esc:
        raise HTTPException(404, "EscrowFactory 가 만든 에스크로가 아닙니다(색인되지 않음)")
    return esc


def _events(db: Session, escrow: str, include_transfers: bool = False) -> list[IndexedEvent]:
    q = select(IndexedEvent).where(IndexedEvent.escrow_address == escrow).order_by(IndexedEvent.block_number, IndexedEvent.log_index)
    rows = list(db.scalars(q))
    return rows if include_transfers else [r for r in rows if r.name != "Transfer"]


def _summary(esc: EscrowIndex, events: list[IndexedEvent]) -> dict[str, Any]:
    st = derive_state(esc, events)
    return {
        "address": esc.address, "propertyId": esc.property_id, "tenant": esc.tenant, "landlord": st["landlord"],
        "deposit": st["deposit"], "balanceDate": esc.balance_date, "endDate": st["endDate"], "docHash": esc.doc_hash,
        "createdAt": esc.created_at, **{k: v for k, v in st.items() if k not in ("landlord", "deposit", "endDate")},
    }


@router.get("/indexer/status", summary="인덱서 진행 상태")
def indexer_status(db: Session = Depends(get_db)):
    return Indexer(get_chain()).status(db)


@router.get("/escrows", summary="에스크로 목록(Factory 가 만든 것만)")
def list_escrows(tenant: str | None = None, landlord: str | None = None, state: str | None = None, db: Session = Depends(get_db)):
    q = select(EscrowIndex).order_by(EscrowIndex.created_block.desc())
    if tenant:
        q = q.where(EscrowIndex.tenant == _addr(tenant))
    if landlord:
        q = q.where(EscrowIndex.landlord == _addr(landlord))
    out = []
    for esc in db.scalars(q):
        s = _summary(esc, _events(db, esc.address))
        if state and s["state"] != state:
            continue
        out.append(s)
    return out


@router.get("/escrows/{address}", summary="에스크로 요약(이벤트로 복원한 상태)")
def get_escrow(address: str, verify_onchain: bool = False, db: Session = Depends(get_db)):
    esc = _escrow(db, address)
    s = _summary(esc, _events(db, esc.address))
    if verify_onchain:  # 색인 상태와 체인 상태 교차 확인
        names = ["Created", "Funded", "Active", "Closed", "Expired", "Cancelled", "Subrogated"]
        on = names[get_chain().escrow(esc.address).functions.state().call()]
        s["onchainState"] = on
        s["consistent"] = on == s["state"]
    return s


@router.get("/escrows/{address}/timeline", summary="계약 타임라인(누가·언제·무엇을 기록했는가)")
def escrow_timeline(address: str, include_transfers: bool = False, db: Session = Depends(get_db)):
    esc = _escrow(db, address)
    who = _labels(esc)
    events = _events(db, esc.address, include_transfers)
    # 이 계약의 매물에 대한 권리 변동(RightsChanged)도 함께 보여준다: 계약 이후 발생한 것만
    prop_events = list(db.scalars(
        select(IndexedEvent).where(IndexedEvent.property_id == esc.property_id, IndexedEvent.contract == "registry",
                                   IndexedEvent.name.in_(["RightsChanged", "TaxArrearsSet"]), IndexedEvent.block_number >= esc.created_block)
        .order_by(IndexedEvent.block_number, IndexedEvent.log_index)))
    merged = sorted([*events, *prop_events], key=lambda e: (e.block_number, e.log_index))
    return {
        "escrow": _summary(esc, events),
        "events": [event_view(e, who, esc) for e in merged],
    }


@router.get("/properties/{key}/timeline", summary="매물 권리 이력(등기 고유번호 또는 propertyId)")
def property_timeline(key: str, db: Session = Depends(get_db)):
    pid = key.lower() if key.startswith("0x") and len(key) == 66 else hx(property_id(key))
    rows = list(db.scalars(
        select(IndexedEvent).where(IndexedEvent.property_id == pid, IndexedEvent.contract.in_(["registry", "factory"]))
        .order_by(IndexedEvent.block_number, IndexedEvent.log_index)))
    who = _labels()
    escrows = [e.address for e in db.scalars(select(EscrowIndex).where(EscrowIndex.property_id == pid))]
    return {"propertyId": pid, "escrows": escrows, "events": [event_view(e, who, None) for e in rows]}


@router.get("/users/{address}/notifications", summary="사용자 알림(권리 변동·체납·지급 등)")
def notifications(address: str, after_id: int = 0, limit: int = Query(100, le=500), db: Session = Depends(get_db)):
    """임차인·임대인이 당사자인 에스크로의 이벤트와, 그 매물의 권리 변동, 본인(임대인)의 체납 변동."""
    a = _addr(address)
    mine = list(db.scalars(select(EscrowIndex).where(or_(EscrowIndex.tenant == a, EscrowIndex.landlord == a))))
    esc_addrs = [e.address for e in mine]
    props = {e.property_id: e for e in mine}
    conds = []
    if esc_addrs:
        conds.append(IndexedEvent.escrow_address.in_(esc_addrs))
        conds.append((IndexedEvent.property_id.in_(list(props)) & IndexedEvent.name.in_(["RightsChanged", "TaxArrearsSet"])))
    q = select(IndexedEvent).where(IndexedEvent.id > after_id, IndexedEvent.name.in_(NOTIFY))
    rows = list(db.scalars(q.where(or_(*conds)).order_by(IndexedEvent.id).limit(limit))) if conds else []
    # 본인에 대한 체납 변동(에스크로가 없어도)
    tax = [r for r in db.scalars(q.where(IndexedEvent.name == "TaxArrearsSet").order_by(IndexedEvent.id)) if r.args.get("landlord", "").lower() == a.lower()]
    seen = {r.id for r in rows}
    rows += [r for r in tax if r.id not in seen]
    rows.sort(key=lambda r: r.id)
    who = _labels()
    # 권리 변동은 계약 생성 이후 것만 알린다
    out = []
    for r in rows[:limit]:
        esc = props.get(r.property_id) if r.property_id else None
        if r.name in ("RightsChanged", "TaxArrearsSet") and esc and r.block_number < esc.created_block:
            continue
        v = event_view(r, who, esc)
        v["severity"] = "warning" if r.name in ("RightsChanged", "TaxArrearsSet", "GuaranteeRejected") else "info"
        out.append(v)
    return {"address": a, "lastId": out[-1]["id"] if out else after_id, "notifications": out}


@router.get("/events", summary="원시 이벤트(증분 조회: after_id)")
def raw_events(after_id: int = 0, limit: int = Query(100, le=500), name: str | None = None, db: Session = Depends(get_db)):
    q = select(IndexedEvent).where(IndexedEvent.id > after_id)
    if name:
        q = q.where(IndexedEvent.name == name)
    who = _labels()
    return [event_view(e, who, None) for e in db.scalars(q.order_by(IndexedEvent.id).limit(limit))]
