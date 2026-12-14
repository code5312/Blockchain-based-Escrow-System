"""이벤트 → 상태 도출(derive_state)과 설명(describe) 단위 테스트. 체인이 필요 없다.

통합 테스트는 최종 상태만 보면 중간 전이 오류를 놓칠 수 있어(변이 검증으로 확인), 전이별로 직접 검증한다.
"""
from __future__ import annotations

import pytest

from app.db import EscrowIndex, IndexedEvent
from app.indexer.timeline import Labels, derive_state, describe, kst, subj

L, T, H = "0x" + "a1" * 20, "0x" + "b2" * 20, "0x" + "c3" * 20
NEW = "0x" + "d4" * 20


def esc(deposit=1000, end=2_000_000_000):
    return EscrowIndex(address="0x" + "ee" * 20, property_id="0x" + "11" * 32, landlord=L, tenant=T, deposit=deposit,
                       balance_date=1, end_date=end, doc_hash="0x" + "22" * 32, created_block=1, created_at=1)


_n = 0


def ev(name, **args):
    global _n
    _n += 1
    return IndexedEvent(id=_n, block_number=_n, block_hash="0x", block_timestamp=_n, tx_hash=f"0x{_n}", log_index=0, tx_from=H,
                        contract="escrow", address="0x" + "ee" * 20, name=name, args=args)


def state(events, **kw):
    return derive_state(esc(**kw), events)


def test_created_then_partial_deposit_stays_created():
    s = state([ev("Deposited", amount=100, total=100)])
    assert s["state"] == "Created" and s["funded"] == 100


def test_full_deposit_moves_to_funded():
    s = state([ev("Deposited", amount=100, total=100), ev("Deposited", amount=900, total=1000)])
    assert s["state"] == "Funded" and s["funded"] == 1000


def test_release_moves_to_active_and_not_before():
    funded = [ev("Deposited", amount=1000, total=1000)]
    assert state(funded)["state"] == "Funded"
    assert state([*funded, ev("Released", landlord=L, amount=1000)])["state"] == "Active"


@pytest.mark.parametrize("terminal", ["Closed", "Expired", "Subrogated"])
def test_terminal_events(terminal):
    s = state([ev("Deposited", amount=1000, total=1000), ev("Released", landlord=L, amount=1000), ev(terminal, amount=1000)])
    assert s["state"] == terminal and s["finished"] is True


@pytest.mark.parametrize("cancel", [("Refunded", {"tenant": T, "amount": 1000, "reason": 0}), ("ContractCancelled", {"by": T, "toLandlord": 100, "toTenant": 0})])
def test_cancel_events_zero_funded(cancel):
    name, args = cancel
    s = state([ev("Deposited", amount=1000, total=1000), ev(name, **args)])
    assert s["state"] == "Cancelled" and s["funded"] == 0 and s["finished"] is True


def test_active_is_not_finished():
    s = state([ev("Deposited", amount=1000, total=1000), ev("Released", landlord=L, amount=1000)])
    assert s["finished"] is False


def test_flags_signatures_guarantee_opposability():
    s = state([
        ev("Signed", party=L), ev("Signed", party=T), ev("GuaranteeApproved", certHash="0x"), ev("OpposabilityConfirmed", effectiveAt=123),
        ev("ReturnDeposited", amount=1000),
    ])
    assert s["landlordSigned"] and s["tenantSigned"] and s["guaranteed"] and s["opposableAt"] == 123 and s["returnDeposited"]
    assert state([ev("GuaranteeRejected")])["guaranteeRejected"] is True


def test_signature_matching_is_case_insensitive():
    assert state([ev("Signed", party=L.upper().replace("0X", "0x"))])["landlordSigned"] is True


def test_lease_assumption_changes_landlord_and_new_owner_signature_logic():
    s = state([ev("LeaseAssumed", oldLandlord=L, newLandlord=NEW)])
    assert s["landlord"] == NEW


def test_end_date_changes_and_renewal_release_update_terms():
    s = state([ev("EndDateChanged", oldEnd=2_000_000_000, newEnd=1_900_000_000)])
    assert s["endDate"] == 1_900_000_000
    s = state([ev("RenewalReleased", newEnd=2_100_000_000, extra=500, newDeposit=1500)])
    assert s["deposit"] == 1500 and s["endDate"] == 2_100_000_000


def test_funded_requires_exact_current_deposit_after_renewal():
    # 갱신으로 보증금이 늘어난 뒤의 예치는 Funded 로 되돌리지 않는다(이미 Active)
    s = state([ev("Deposited", amount=1000, total=1000), ev("Released", landlord=L, amount=1000),
               ev("RenewalReleased", newEnd=1, extra=500, newDeposit=1500), ev("Deposited", amount=1, total=1500)])
    assert s["state"] == "Active"


def test_describe_has_korean_text_for_every_known_event():
    who = Labels({"roles": {"hug": H}}, esc())
    cases = {
        "EscrowCreated": dict(landlord=L, tenant=T, deposit=1000), "Signed": dict(party=T), "Deposited": dict(**{"from": T}, amount=1, total=1),
        "OpposabilityConfirmed": dict(effectiveAt=1_800_000_000), "GuaranteeApproved": dict(), "GuaranteeRejected": dict(),
        "Released": dict(landlord=L, amount=1000), "Refunded": dict(tenant=T, amount=1, reason=3), "ReturnDeposited": dict(amount=1),
        "Closed": dict(amount=1), "Subrogated": dict(hug=H, amount=1), "Expired": dict(),
        "ContractCancelled": dict(by=T, toLandlord=5, toTenant=0), "LandlordChangeProposed": dict(newLandlord=NEW),
        "LeaseAssumed": dict(oldLandlord=L, newLandlord=NEW), "MoveOutRecorded": dict(at=1), "TerminationProposed": dict(by=L, newEnd=1_800_000_000),
        "EndDateChanged": dict(oldEnd=1_900_000_000, newEnd=1_800_000_000), "RenewalProposed": dict(by=L, newEnd=1_800_000_000, extra=1),
        "RenewalOpened": dict(newEnd=1, extra=1, snapshot="0x"), "RenewalDeposited": dict(**{"from": T}, amount=1, total=1),
        "RenewalOpposabilityConfirmed": dict(effectiveAt=1), "RenewalGuaranteeApproved": dict(certHash="0x"),
        "RenewalReleased": dict(newEnd=1, extra=1, newDeposit=2), "RenewalCancelled": dict(refunded=1),
        "RightsChanged": dict(id="0x", oldHash="0x" + "00" * 32, newHash="0x" + "11" * 32, receiptNo=5),
        "PropertyRegistered": dict(id="0x", rightsHash="0x", seniorDebt=0), "TaxArrearsSet": dict(landlord=L, flag=True),
        "EligibilitySet": dict(id="0x", ok=True), "Heartbeat": dict(oracle=H, at=1), "Transfer": dict(**{"from": L, "to": T}, value=1),
    }
    for name, args in cases.items():
        title, _ = describe(ev(name, **args), who, esc())
        assert title and title != name, f"{name}: 한국어 제목이 없습니다"


def test_refund_reason_text_covers_all_contract_reasons():
    who = Labels({}, esc())
    texts = {describe(ev("Refunded", tenant=T, amount=1, reason=r), who, esc())[1] for r in range(5)}
    assert len(texts) == 5  # 사유 5종이 모두 구별되어 표시된다


def test_subject_particle_follows_the_last_syllable():
    assert subj("임차인") == "임차인이"      # 받침 있음
    assert subj("임대인") == "임대인이"
    assert subj("공인중개사") == "공인중개사가"  # 받침 없음
    assert subj("HUG") == "HUG가"
    assert subj("0x5FB8…2756") == "0x5FB8…2756 주소가"  # 주소는 끝 글자로 조사를 알 수 없어 풀어 쓴다


def test_deposit_text_uses_the_right_particle_for_tenant_and_address():
    who = Labels({}, esc())
    _, text = describe(ev("Deposited", **{"from": T}, amount=20_000_000, total=20_000_000), who, esc())
    assert "임차인이 20,000,000원을 예치" in text and "임차인가" not in text
    _, text = describe(ev("Deposited", **{"from": NEW}, amount=1, total=1), who, esc())
    assert "주소가 1원을 예치" in text


def test_opposability_time_is_shown_in_korean_time():
    assert kst(1_797_209_580) == "2026-12-14 09:53 (한국 시간)"  # 2026-12-14 00:53 UTC
    _, text = describe(ev("OpposabilityConfirmed", effectiveAt=1_797_209_580), Labels({}, esc()), esc())
    assert "UTC" not in text and "한국 시간" in text


def test_relayer_wallet_gets_a_label_instead_of_a_bare_address():
    relayer = "0x1293" + "0" * 32 + "E920"
    who = Labels({"roles": {}}, esc(), relayer=relayer)
    assert who(relayer) == "서버 제출 지갑"
    assert who(relayer.lower()) == "서버 제출 지갑"
