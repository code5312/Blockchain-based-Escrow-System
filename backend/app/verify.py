"""공개 검증 API (설계서 7.2 / Decision Tree Q6).

임차인이 등기부 자료(등기 고유번호, 소유자 해시, 마지막 접수번호, 권리 목록)를 입력하면
서버가 '체인의 값'과 대조한다. 계산에는 기관 DB 를 쓰지 않는다. 입력값과 체인만 사용한다.
"""
from __future__ import annotations

from typing import Any, Literal

from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from web3 import Web3

from .chain import get_chain
from .rights import KIND_CODES, Enc, compute_rights_hash, hx, property_id, senior_debt

router = APIRouter(prefix="/api/verify", tags=["공개 검증"])


class EncIn(BaseModel):
    kind: Literal["MORTGAGE", "SEIZURE", "INJUNCTION", "LEASE_REGISTRATION"]
    maxAmount: int = Field(ge=0)
    receiptNo: int = Field(ge=0)


class VerifyIn(BaseModel):
    registryNo: str
    ownerIdHash: str = Field(pattern=r"^0x[0-9a-fA-F]{64}$", description="등기소가 열람본과 함께 제공하는 HMAC 값")
    lastReceiptNo: int = Field(ge=0)
    encumbrances: list[EncIn] = []
    escrowAddress: str | None = Field(None, pattern=r"^0x[0-9a-fA-F]{40}$")
    registrySignature: str | None = Field(None, description="열람본 서명(선택). 있으면 서명자를 체인의 등기소 오라클과 대조")


def _onchain(chain, pid: bytes) -> dict[str, Any]:
    rights_hash, debt, last, eligible, exists = chain.registry.functions.props(pid).call()
    return {"exists": exists, "rightsHash": hx(rights_hash), "seniorDebt": debt, "lastReceiptNo": last, "eligible": eligible}


@router.post("/rights", summary="입력한 등기부 자료로 rightsHash 를 계산해 체인 값과 대조")
def verify_rights(body: VerifyIn) -> dict[str, Any]:
    chain = get_chain()
    encs = [Enc(e.kind, e.maxAmount, e.receiptNo) for e in body.encumbrances]
    computed = compute_rights_hash(body.registryNo, bytes.fromhex(body.ownerIdHash[2:]), body.lastReceiptNo, encs)
    pid = property_id(body.registryNo)
    on = _onchain(chain, pid)
    matches = on["exists"] and hx(computed) == on["rightsHash"]
    debt = senior_debt(encs)

    result: dict[str, Any] = {
        "propertyId": hx(pid),
        "computedRightsHash": hx(computed),
        "onchain": on,
        "matches": matches,
        "computedSeniorDebt": debt,
        "seniorDebtMatches": on["exists"] and debt == on["seniorDebt"],
        "diagnosis": _diagnose(body, on, matches),
    }

    if body.registrySignature:
        try:
            signer = Account.recover_message(encode_defunct(hexstr=hx(computed)), signature=body.registrySignature)
            result["signature"] = {"signer": signer, "isRegistryOracle": signer == chain.registry.functions.registryOracle().call()}
        except Exception:  # noqa: BLE001
            result["signature"] = {"error": "서명 형식이 올바르지 않습니다"}

    if body.escrowAddress:
        esc = chain.escrow(body.escrowAddress)
        if not chain.factory.functions.isEscrow(esc.address).call():
            raise HTTPException(400, "EscrowFactory 가 만든 에스크로가 아닙니다 (isEscrow=false)")
        snap = hx(esc.functions.rightsSnapshot().call())
        result["escrow"] = {
            "address": esc.address,
            "rightsSnapshot": snap,
            "unchangedSinceContract": snap == on["rightsHash"],
            "inputMatchesSnapshot": snap == hx(computed),
            "state": ["Created", "Funded", "Active", "Closed", "Expired", "Cancelled", "Subrogated"][esc.functions.state().call()],
        }
    return result


def _diagnose(body: VerifyIn, on: dict[str, Any], matches: bool) -> str:
    if not on["exists"]:
        return "체인에 등록되지 않은 매물입니다(등기 고유번호를 확인하세요)."
    if matches:
        return "일치: 입력한 등기부 자료로 계산한 값이 체인에 기록된 rightsHash 와 같습니다."
    if body.lastReceiptNo < on["lastReceiptNo"]:
        return f"불일치: 입력한 마지막 접수번호({body.lastReceiptNo})가 체인({on['lastReceiptNo']})보다 낮습니다. 열람본이 오래되었거나, 그 이후 새 접수가 있었습니다."
    if body.lastReceiptNo > on["lastReceiptNo"]:
        return f"불일치: 입력한 접수번호({body.lastReceiptNo})가 체인({on['lastReceiptNo']})보다 높습니다. 오라클 반영이 지연되었을 수 있습니다."
    return "불일치: 접수번호는 같지만 소유자·권리 목록·등기번호 중 하나가 다릅니다."


@router.get("/property/{registry_no}", summary="체인에 기록된 매물 상태 조회")
def onchain_property(registry_no: str) -> dict[str, Any]:
    chain = get_chain()
    pid = property_id(registry_no)
    return {"registryNo": registry_no, "propertyId": hx(pid), **_onchain(chain, pid)}
