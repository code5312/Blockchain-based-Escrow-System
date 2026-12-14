"""이벤트 → 한국어 타임라인, 이벤트로부터 에스크로 상태 도출."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from ..db import EscrowIndex, IndexedEvent

REFUND_REASONS = {0: "권리 변동 감지", 1: "잔금 미예치(기한 경과)", 2: "보증 거절", 3: "임대인 국세 체납", 4: "지급 조건 미충족(기한 경과)"}
TERMINAL = {"Closed", "Expired", "Cancelled", "Subrogated"}


def _batchim(word: str) -> bool | None:
    """마지막 글자가 한글이면 받침 유무, 아니면 None."""
    c = word[-1:]
    if "가" <= c <= "힣":
        return (ord(c) - 0xAC00) % 28 != 0
    return None


def subj(label: str) -> str:
    """주어 표시(이/가). 한글이면 받침으로 고르고, 주소·영문은 '주소가'처럼 읽히게 풀어 쓴다."""
    b = _batchim(label)
    if b is not None:
        return label + ("이" if b else "가")
    return f"{label} 주소가" if label.startswith("0x") else f"{label}가"


def kst(ts: int) -> str:
    return f"{datetime.fromtimestamp(ts, timezone.utc) + timedelta(hours=9):%Y-%m-%d %H:%M} (한국 시간)"


def won(v: Any) -> str:
    return f"{int(v):,}원"


def short(a: str) -> str:
    return f"{a[:6]}…{a[-4:]}"


class Labels:
    """주소 → 역할 라벨. 배포 정보의 기관 주소와 에스크로의 임대인·임차인을 쓴다."""

    def __init__(self, deployment: dict[str, Any], escrow: EscrowIndex | None = None, relayer: str | None = None):
        self.m: dict[str, str] = {}
        if relayer:  # 서버가 트랜잭션을 대신 제출하는 지갑(누구나 호출할 수 있는 함수의 호출자로 나타난다)
            self.m[relayer.lower()] = "서버 제출 지갑"
        names = {"bank": "에스크로 은행", "hug": "HUG", "registryOracle": "등기소 오라클", "taxOracle": "국세청 오라클",
                 "civilOracle": "주민센터 오라클", "admin": "관리자", "broker": "공인중개사"}
        for k, v in deployment.get("roles", {}).items():
            self.m[v.lower()] = names.get(k, k)
        if escrow:
            self.m[escrow.landlord.lower()] = "임대인"
            self.m[escrow.tenant.lower()] = "임차인"

    def __call__(self, addr: str) -> str:
        return self.m.get(addr.lower(), short(addr))


def describe(e: IndexedEvent, who: Labels, escrow: EscrowIndex | None = None) -> tuple[str, str]:
    """(제목, 설명)"""
    a = e.args
    n = e.name
    deposit = escrow.deposit if escrow else None
    if n == "EscrowCreated":
        return "에스크로 생성", f"{who(a['landlord'])}·{who(a['tenant'])} 계약, 보증금 {won(a['deposit'])}"
    if n == "Signed":
        return f"{who(a['party'])} 서명", "계약서에 서명했습니다"
    if n == "Deposited":
        tail = f" (누적 {won(a['total'])} / {won(deposit)})" if deposit else f" (누적 {won(a['total'])})"
        return "보증금 예치", f"{subj(who(a['from']))} {won(a['amount'])}을 예치{tail}"
    if n == "OpposabilityConfirmed":
        return "대항력 발생 시각 기록", f"대항력 효력 시각: {kst(int(a['effectiveAt']))}"
    if n == "GuaranteeApproved":
        return "보증 승인", "HUG가 반환보증을 승인했습니다"
    if n == "GuaranteeRejected":
        return "보증 거절", "HUG가 반환보증을 거절했습니다 → 환불 가능"
    if n == "Released":
        return "임대인에게 보증금 지급", f"모든 조건 충족: {won(a['amount'])}이 {who(a['landlord'])}에게 지급되었습니다"
    if n == "Refunded":
        reason = REFUND_REASONS.get(int(a["reason"]), str(a["reason"]))
        return "임차인에게 환불", f"{won(a['amount'])} 환불 · 사유: {reason}"
    if n == "ReturnDeposited":
        return "반환금 예치", f"임대인이 반환금 {won(a['amount'])}을 에스크로에 예치했습니다"
    if n == "Closed":
        return "계약 종료(반환 완료)", f"임차인에게 {won(a['amount'])} 반환"
    if n == "Subrogated":
        return "HUG 대위변제", f"만기 미반환으로 HUG가 임차인에게 {won(a['amount'])}을 대신 지급 (구상채권 발생)"
    if n == "Expired":
        return "계약 만료(미서명)", "기한 내 양측 서명이 없어 계약이 만료되었습니다"
    if n == "ContractCancelled":
        if int(a["toLandlord"]) > 0:
            return "임차인 계약 해제", f"계약금 {won(a['toLandlord'])}을 포기하고 해제 → 임대인에게 귀속"
        return "임대인 계약 해제(배액 상환)", f"임차인에게 {won(a['toTenant'])} 지급 (계약금의 2배)"
    if n == "LandlordChangeProposed":
        return "임대인 변경 지정", f"등기소가 소유권 이전을 확인하고 새 소유자를 지정: {short(a['newLandlord'])}"
    if n == "LeaseAssumed":
        return "임대인 지위 승계", f"{subj(short(a['newLandlord']))} 임대인 지위를 승계했습니다"
    if n == "MoveOutRecorded":
        return "전출 기록", "주민센터가 임차인의 전출을 기록했습니다"
    if n == "TerminationProposed":
        return "합의 해지 제안", f"만기를 {datetime.fromtimestamp(int(a['newEnd']), timezone.utc):%Y-%m-%d}로 앞당기는 제안"
    if n == "EndDateChanged":
        return "만기일 변경", f"{datetime.fromtimestamp(int(a['oldEnd']), timezone.utc):%Y-%m-%d} → {datetime.fromtimestamp(int(a['newEnd']), timezone.utc):%Y-%m-%d}"
    if n == "RenewalProposed":
        return "갱신 제안", f"증액 {won(a['extra'])}, 새 만기 {datetime.fromtimestamp(int(a['newEnd']), timezone.utc):%Y-%m-%d}"
    if n == "RenewalOpened":
        return "갱신 합의", "증액분은 새 권리 스냅샷으로 같은 지급 조건을 다시 거칩니다"
    if n == "RenewalDeposited":
        return "증액분 예치", f"{won(a['amount'])} 예치 (누적 {won(a['total'])})"
    if n == "RenewalOpposabilityConfirmed":
        return "증액분 대항력 기록", ""
    if n == "RenewalGuaranteeApproved":
        return "증액분 보증 승인", ""
    if n == "RenewalReleased":
        return "갱신 완료", f"증액 {won(a['extra'])} 지급, 보증금 {won(a['newDeposit'])}"
    if n == "RenewalCancelled":
        return "갱신 취소", f"예치된 {won(a['refunded'])} 환급"
    if n == "RightsChanged":
        return "권리관계 변동 감지", f"등기소가 접수번호 {a['receiptNo']}로 권리 변동을 기록 (해시 {a['oldHash'][:10]}… → {a['newHash'][:10]}…)"
    if n == "PropertyRegistered":
        return "매물 등록", f"등기소가 권리 스냅샷을 기록 (선순위 채권 {won(a['seniorDebt'])})"
    if n == "TaxArrearsSet":
        return ("국세 체납 등록" if a["flag"] else "국세 체납 해제"), f"임대인 {short(a['landlord'])}"
    if n == "EligibilitySet":
        return ("보증 가능 판정" if a["ok"] else "보증 불가 판정"), "HUG 사전 심사"
    if n == "Heartbeat":
        return "오라클 생존 신호", who(a["oracle"])
    if n == "Transfer":
        return "토큰 이동", f"{who(a['from'])} → {who(a['to'])} {won(a['value'])}"
    return n, ""


def derive_state(escrow: EscrowIndex, events: list[IndexedEvent]) -> dict[str, Any]:
    """이벤트만으로 에스크로 상태를 복원한다. 체인의 state() 와 일치해야 한다(테스트로 검증)."""
    st: dict[str, Any] = {
        "state": "Created", "funded": 0, "deposit": escrow.deposit, "endDate": escrow.end_date, "landlord": escrow.landlord,
        "landlordSigned": False, "tenantSigned": False, "guaranteed": False, "guaranteeRejected": False,
        "opposableAt": None, "returnDeposited": False,
    }
    for e in events:
        a, n = e.args, e.name
        if n == "Signed":
            if a["party"].lower() == st["landlord"].lower():
                st["landlordSigned"] = True
            elif a["party"].lower() == escrow.tenant.lower():
                st["tenantSigned"] = True
        elif n == "Deposited":
            st["funded"] = int(a["total"])
            if st["state"] == "Created" and st["funded"] == st["deposit"]:
                st["state"] = "Funded"
        elif n == "OpposabilityConfirmed":
            st["opposableAt"] = int(a["effectiveAt"])
        elif n == "GuaranteeApproved":
            st["guaranteed"] = True
        elif n == "GuaranteeRejected":
            st["guaranteeRejected"] = True
        elif n == "Released":
            st["state"] = "Active"
        elif n == "ReturnDeposited":
            st["returnDeposited"] = True
        elif n in ("Refunded", "ContractCancelled"):
            st["state"] = "Cancelled"
            st["funded"] = 0
        elif n in ("Closed", "Expired", "Subrogated"):
            st["state"] = n
        elif n == "LeaseAssumed":
            st["landlord"] = a["newLandlord"]
        elif n == "EndDateChanged":
            st["endDate"] = int(a["newEnd"])
        elif n == "RenewalReleased":
            st["deposit"] = int(a["newDeposit"])
            st["endDate"] = int(a["newEnd"])
    st["finished"] = st["state"] in TERMINAL
    return st


def event_view(e: IndexedEvent, who: Labels, escrow: EscrowIndex | None) -> dict[str, Any]:
    title, detail = describe(e, who, escrow)
    return {
        "id": e.id, "name": e.name, "title": title, "detail": detail, "contract": e.contract,
        "blockNumber": e.block_number, "timestamp": e.block_timestamp, "txHash": e.tx_hash, "logIndex": e.log_index,
        # 기록 주체: EIP-712 서명자가 있으면 서명자(오라클), 없으면 트랜잭션 전송자. 제출자(릴레이어)는 따로 표기
        "recordedBy": who(e.signer or e.tx_from), "recordedByAddress": e.signer or e.tx_from,
        "submittedBy": who(e.tx_from), "submittedByAddress": e.tx_from, "args": e.args,
        "escrow": e.escrow_address, "propertyId": e.property_id,
    }
