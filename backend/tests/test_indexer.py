"""이벤트 인덱서 + 타임라인 API 통합 테스트 (실제 anvil 체인)."""
from __future__ import annotations

import os

import pytest
from sqlalchemy import func, select

from app import chain as chain_mod
from app import config, db
from app.chain import RevertError, get_chain
from app.db import Alert, IndexedEvent, meta_set, session
from app.indexer import core
from app.indexer.core import CURSOR_KEY, Indexer
from app.oracle import adapter
from app.rights import hx, property_id
from tests.helpers import H, STATES, create_property, drain, make_deal, mine, rno


class Idx:
    """테스트용 인덱서 조작 도구(매번 새 Indexer 인스턴스 = 프로세스 재시작과 같은 효과)."""

    def sync(self) -> int:
        s = session()
        try:
            return Indexer(get_chain()).sync_once(s)
        finally:
            s.close()

    def events(self, **flt) -> list[IndexedEvent]:
        s = session()
        try:
            q = select(IndexedEvent).order_by(IndexedEvent.block_number, IndexedEvent.log_index)
            for k, v in flt.items():
                q = q.where(getattr(IndexedEvent, k) == v)
            return list(s.scalars(q))
        finally:
            s.close()

    def count(self) -> int:
        s = session()
        try:
            return s.scalar(select(func.count()).select_from(IndexedEvent))
        finally:
            s.close()


@pytest.fixture
def idx(app_env, http, tmp_path, monkeypatch):
    """확정 블록 0, 테스트마다 비어 있는 새 DB. 끝나면 원래 DB 로 복구한다."""
    monkeypatch.setenv("CONFIRMATIONS", "0")
    config.get_settings.cache_clear()
    core._learned.clear()  # 범위 제한 학습값이 다른 테스트로 새지 않게
    original = os.environ["DATABASE_URL"]
    db.init_db(f"sqlite:///{tmp_path / 'idx.db'}")
    yield Idx()
    db.init_db(original)
    config.get_settings.cache_clear()


def register_direct(chain, registry_no: str, rights: bytes = b"\x01" * 32, receipt: int = 1) -> None:
    chain.send("registry_oracle", chain.registry.functions.registerProperty(property_id(registry_no), rights, 0, receipt))


# ---------------------------------------------------------------- 타임라인: 시나리오 A
def test_timeline_scenario_A_full_cycle_and_state_matches_chain(idx, http):
    chain = get_chain()
    n, esc, landlord, tenant = make_deal(http)
    db_ = session()
    adapter.send_heartbeats(db_, chain)
    db_.close()
    chain.send("deployer", esc.functions.release())
    chain.send("landlord", chain.token.functions.approve(esc.address, DEPOSIT := 1_000_000))
    chain.send("landlord", esc.functions.depositReturn())
    chain.send("tenant", esc.functions.confirmMoveOut())
    idx.sync()

    r = http.get(f"/api/escrows/{esc.address}/timeline").json()
    names = [e["name"] for e in r["events"]]
    assert names == ["EscrowCreated", "Signed", "Signed", "Deposited", "GuaranteeApproved", "OpposabilityConfirmed",
                     "Released", "ReturnDeposited", "Closed"]
    by = {e["name"]: e for e in r["events"]}
    # 설계서 4장: "누가 이 사실을 기록했는가"가 주소로 남는다
    assert by["OpposabilityConfirmed"]["recordedBy"] == "주민센터 오라클"
    assert by["GuaranteeApproved"]["recordedBy"] == "HUG"
    assert by["EscrowCreated"]["recordedBy"] == "공인중개사"
    assert {e["recordedBy"] for e in r["events"] if e["name"] == "Signed"} == {"임대인", "임차인"}
    assert "1,000,000원" in by["Deposited"]["detail"]
    assert all(e["txHash"].startswith("0x") and e["timestamp"] > 0 for e in r["events"])

    s = http.get(f"/api/escrows/{esc.address}", params={"verify_onchain": True}).json()
    assert s["state"] == "Closed" and s["finished"] is True
    assert s["consistent"] is True  # 이벤트로 복원한 상태 == 체인 state()
    assert s["onchainState"] == STATES[esc.functions.state().call()] == "Closed"
    assert s["tenant"] == tenant and s["landlord"] == landlord and s["deposit"] == DEPOSIT


def test_intermediate_states_match_chain_at_each_step(idx, http):
    """최종 상태만 보면 중간 전이 오류를 놓친다(변이 검증으로 확인). 단계마다 체인 state()와 대조한다."""
    chain = get_chain()
    n, esc, landlord, tenant = make_deal(http)

    def check(expected):
        idx.sync()
        s = http.get(f"/api/escrows/{esc.address}", params={"verify_onchain": True}).json()
        assert s["state"] == expected == s["onchainState"] and s["consistent"] is True, s

    check("Funded")
    db_ = session()
    adapter.send_heartbeats(db_, chain)
    db_.close()
    chain.send("deployer", esc.functions.release())
    check("Active")
    chain.send("landlord", chain.token.functions.approve(esc.address, 1_000_000))
    chain.send("landlord", esc.functions.depositReturn())
    s = http.get(f"/api/escrows/{esc.address}").json()
    idx.sync()
    s = http.get(f"/api/escrows/{esc.address}").json()
    assert s["state"] == "Active" and s["returnDeposited"] is True
    chain.send("tenant", esc.functions.confirmMoveOut())
    check("Closed")


# ---------------------------------------------------------------- 타임라인: 시나리오 B + 알림
def test_timeline_scenario_B_rights_change_visible_and_notified(idx, http):
    chain = get_chain()
    n, esc, landlord, tenant = make_deal(http)
    http.post(f"/mock/registry/properties/{n}/encumbrances", headers=H, json={"kind": "MORTGAGE", "max_amount": 150_000_000})
    drain()
    db_ = session()
    adapter.send_heartbeats(db_, chain)
    db_.close()
    with pytest.raises(RevertError, match="rights changed"):
        chain.send("deployer", esc.functions.release())
    chain.send("deployer", esc.functions.refund())
    idx.sync()

    r = http.get(f"/api/escrows/{esc.address}/timeline").json()
    names = [e["name"] for e in r["events"]]
    assert "RightsChanged" in names and names[-1] == "Refunded"
    assert names.index("RightsChanged") < names.index("Refunded")
    changed = next(e for e in r["events"] if e["name"] == "RightsChanged")
    assert changed["recordedBy"] == "등기소 오라클"  # 릴레이어가 제출해도 기록 주체는 서명한 오라클
    refunded = next(e for e in r["events"] if e["name"] == "Refunded")
    assert "권리 변동 감지" in refunded["detail"]
    s = http.get(f"/api/escrows/{esc.address}", params={"verify_onchain": True}).json()
    assert s["state"] == "Cancelled" and s["consistent"] is True and s["funded"] == 0

    # 임차인 알림: 권리 변동이 경고로, 환불까지 도착
    nt = http.get(f"/api/users/{tenant}/notifications").json()
    got = {x["name"]: x for x in nt["notifications"]}
    assert got["RightsChanged"]["severity"] == "warning" and got["Refunded"]["severity"] == "info"
    # 증분 조회: 마지막 id 이후에는 새 알림이 없다
    again = http.get(f"/api/users/{tenant}/notifications", params={"after_id": nt["lastId"]}).json()
    assert again["notifications"] == []


def test_property_timeline_and_tax_notification_for_landlord(idx, http):
    chain = get_chain()
    n = create_property(http)
    http.post("/mock/hug/eligibility", headers=H, json={"registry_no": n, "eligible": True})
    http.post(f"/mock/registry/properties/{n}/encumbrances", headers=H, json={"kind": "SEIZURE", "max_amount": 5})
    drain()
    landlord = chain.address("landlord")
    http.post("/mock/tax/arrears", headers=H, json={"landlord_address": landlord, "arrears": True})
    drain()
    idx.sync()

    t = http.get(f"/api/properties/{n}/timeline").json()
    assert [e["name"] for e in t["events"]] == ["PropertyRegistered", "EligibilitySet", "RightsChanged"]
    assert t["propertyId"] == hx(property_id(n))
    # 에스크로가 없어도 본인에 대한 체납 변동은 알린다
    nt = http.get(f"/api/users/{landlord}/notifications").json()
    assert any(x["name"] == "TaxArrearsSet" and x["severity"] == "warning" for x in nt["notifications"])
    http.post("/mock/tax/arrears", headers=H, json={"landlord_address": landlord, "arrears": False})
    drain()


@pytest.mark.parametrize("mode", ["sig", "direct"])
def test_recorded_by_is_the_oracle_even_when_a_relayer_submits(idx, http, monkeypatch, mode):
    """설계서 4장: '누가 이 사실을 기록했는가'가 주소로 남는다. sig 모드에서는 트랜잭션 전송자가 릴레이어이므로
    calldata 의 EIP-712 서명에서 서명자를 복원해 기록 주체로 보여 줘야 한다."""
    monkeypatch.setenv("ORACLE_SUBMIT_MODE", mode)
    config.get_settings.cache_clear()
    chain_mod.reset_chain()
    chain = get_chain()
    n = create_property(http)
    http.post(f"/mock/registry/properties/{n}/encumbrances", headers=H, json={"kind": "MORTGAGE", "max_amount": 1})
    http.post("/mock/tax/arrears", headers=H, json={"landlord_address": chain.address("landlord"), "arrears": False})
    drain()
    idx.sync()
    evs = {e["name"]: e for e in http.get(f"/api/properties/{n}/timeline").json()["events"]}
    assert evs["PropertyRegistered"]["recordedBy"] == "등기소 오라클"
    assert evs["RightsChanged"]["recordedBy"] == "등기소 오라클"
    tax = http.get("/api/events", params={"name": "TaxArrearsSet"}).json()[-1]
    assert tax["recordedBy"] == "국세청 오라클"
    if mode == "sig":  # 제출자는 릴레이어(deployer), 기록 주체와 다르다
        assert evs["RightsChanged"]["submittedByAddress"] == chain.address("deployer")
        assert evs["RightsChanged"]["recordedByAddress"] == chain.address("registry_oracle")
    else:
        assert evs["RightsChanged"]["submittedByAddress"] == chain.address("registry_oracle")


def test_rights_change_before_contract_creation_is_not_notified(idx, http):
    """알림은 계약 생성 이후의 권리 변동만. 계약 전에 이미 있던 근저당은 스냅샷에 반영되어 있다."""
    chain = get_chain()
    n = create_property(http)
    http.post(f"/mock/registry/properties/{n}/encumbrances", headers=H, json={"kind": "MORTGAGE", "max_amount": 100})
    http.post("/mock/hug/eligibility", headers=H, json={"registry_no": n, "eligible": True})
    drain()
    tenant = chain.address("tenant")
    now = chain.now()
    chain.send("broker", chain.factory.functions.createEscrow(property_id(n), chain.address("landlord"), tenant, 5, now + 86400, now + 86400 * 400, b"\x01" * 32))
    esc = chain.factory.functions.activeEscrow(property_id(n)).call()
    http.post(f"/mock/registry/properties/{n}/encumbrances", headers=H, json={"kind": "MORTGAGE", "max_amount": 200})  # 계약 이후
    drain()
    idx.sync()
    mine_ = [x for x in http.get(f"/api/users/{tenant}/notifications").json()["notifications"] if x["propertyId"] == hx(property_id(n))]
    changed = [x for x in mine_ if x["name"] == "RightsChanged"]
    assert len(changed) == 1  # 계약 이후의 변동만
    tl = [e["name"] for e in http.get(f"/api/escrows/{esc}/timeline").json()["events"]]
    assert tl.count("RightsChanged") == 1


def test_unknown_or_fake_escrow_is_not_served(idx, http):
    assert http.get("/api/escrows/0x" + "ab" * 20).status_code == 404
    assert http.get("/api/escrows/0x" + "ab" * 20 + "/timeline").status_code == 404
    assert http.get("/api/escrows/not-an-address").status_code == 400


# ---------------------------------------------------------------- 재시작 / 멱등성 / 청크
def test_resume_after_restart_catches_missed_blocks_without_duplicates(idx):
    chain = get_chain()
    a, b = rno(), rno()
    register_direct(chain, a)
    idx.sync()
    assert len(idx.events(property_id=hx(property_id(a)))) == 1
    cursor_before = _cursor()

    # 인덱서가 꺼져 있는 동안 여러 블록이 생긴다
    register_direct(chain, b)
    chain.send("registry_oracle", chain.registry.functions.updateRights(property_id(b), b"\x02" * 32, 7, 2))
    mine(chain)
    assert idx.sync() >= 2  # 새 프로세스(새 Indexer)가 이어서 처리
    assert _cursor() > cursor_before
    ev = [e.name for e in idx.events(property_id=hx(property_id(b)))]
    assert ev == ["PropertyRegistered", "RightsChanged"]
    assert idx.sync() == 0  # 더 처리할 것이 없다
    _assert_no_duplicates()


def test_reindexing_same_range_is_idempotent(idx):
    chain = get_chain()
    register_direct(chain, rno())
    idx.sync()
    total = idx.count()
    s = session()
    meta_set(s, CURSOR_KEY, "-1")  # 커서를 처음으로 되돌려 전부 다시 읽는다
    s.commit()
    s.close()
    idx.sync()
    assert idx.count() == total
    _assert_no_duplicates()


def test_small_chunks_and_adaptive_range_give_same_result(idx, monkeypatch):
    chain = get_chain()
    for _ in range(3):
        register_direct(chain, rno())
    idx.sync()
    baseline = _signature(idx)

    def reset():
        s = session()
        s.execute(IndexedEvent.__table__.delete())
        from app.db import Checkpoint, EscrowIndex
        s.execute(EscrowIndex.__table__.delete())
        s.execute(Checkpoint.__table__.delete())
        meta_set(s, CURSOR_KEY, "-1")
        s.commit()
        s.close()

    # 1블록씩
    reset()
    monkeypatch.setenv("LOG_BLOCK_RANGE", "1")
    config.get_settings.cache_clear()
    idx.sync()
    assert _signature(idx) == baseline

    # 공급자가 3블록 넘는 범위를 거부하는 상황: 자동으로 범위를 줄여 같은 결과
    reset()
    monkeypatch.setenv("LOG_BLOCK_RANGE", "500")
    config.get_settings.cache_clear()
    orig = Indexer._get_logs
    calls = {"rejected": 0}

    def limited(self, lo, hi, addresses):
        if hi - lo + 1 > 3:
            calls["rejected"] += 1
            raise ValueError("query exceeds max block range")
        return orig(self, lo, hi, addresses)

    monkeypatch.setattr(Indexer, "_get_logs", limited)
    idx.sync()
    assert calls["rejected"] > 0
    assert _signature(idx) == baseline

    # 학습: 한 번 알아낸 제한은 새 Indexer 인스턴스(다음 틱)에도 적용되어 같은 실패를 반복하지 않는다
    assert core._learned.get("span", 500) <= 3
    before = calls["rejected"]
    register_direct(chain, rno())
    idx.sync()
    assert calls["rejected"] == before, "학습한 범위 제한을 무시하고 다시 실패했습니다"


def test_confirmations_delay_indexing_of_latest_blocks(idx, monkeypatch):
    chain = get_chain()
    monkeypatch.setenv("CONFIRMATIONS", "2")
    config.get_settings.cache_clear()
    n = rno()
    idx.sync()
    register_direct(chain, n)
    idx.sync()
    assert idx.events(property_id=hx(property_id(n))) == []  # 아직 확정되지 않음
    mine(chain)
    mine(chain)
    idx.sync()
    assert len(idx.events(property_id=hx(property_id(n)))) == 1


# ---------------------------------------------------------------- reorg
def test_reorg_rolls_back_orphaned_events_and_indexes_new_chain(idx):
    chain = get_chain()
    idx.sync()
    a, b = rno(), rno()
    snap = chain.w3.provider.make_request("evm_snapshot", [])["result"]
    register_direct(chain, a)
    idx.sync()
    assert len(idx.events(property_id=hx(property_id(a)))) == 1  # reorg 되기 전에는 색인됨

    assert chain.w3.provider.make_request("evm_revert", [snap])["result"] is True  # 블록이 사라진다
    register_direct(chain, b)  # 같은 높이에 다른 블록
    idx.sync()

    assert idx.events(property_id=hx(property_id(a))) == []  # 고아가 된 이벤트는 삭제
    assert len(idx.events(property_id=hx(property_id(b)))) == 1
    s = session()
    warn = [x.message for x in s.scalars(select(Alert)) if x.source == "indexer"]
    s.close()
    assert any("reorg" in m for m in warn)
    _assert_no_duplicates()
    # 이후 정상 진행
    register_direct(chain, rno())
    assert idx.sync() == 1


def test_indexer_status_reports_lag(idx, http):
    idx.sync()
    st = http.get("/api/indexer/status").json()
    assert st["lag"] == 0 and st["head"] >= st["cursor"] and st["confirmations"] == 0
    register_direct(get_chain(), rno())
    assert http.get("/api/indexer/status").json()["lag"] >= 1


def test_raw_events_incremental_polling(idx, http):
    chain = get_chain()
    idx.sync()
    last = max([e.id for e in idx.events()] or [0])
    register_direct(chain, rno())
    idx.sync()
    new = http.get("/api/events", params={"after_id": last}).json()
    assert [e["name"] for e in new] == ["PropertyRegistered"]
    assert http.get("/api/events", params={"after_id": new[-1]["id"]}).json() == []


# ---------------------------------------------------------------- 헬퍼
def _cursor() -> int:
    s = session()
    try:
        return int(db.meta_get(s, CURSOR_KEY, "-1"))
    finally:
        s.close()


def _signature(idx: Idx) -> list[tuple]:
    return [(e.tx_hash, e.log_index, e.name, str(e.args)) for e in idx.events()]


def _assert_no_duplicates() -> None:
    s = session()
    dup = s.execute(select(IndexedEvent.tx_hash, IndexedEvent.log_index, func.count()).group_by(IndexedEvent.tx_hash, IndexedEvent.log_index)
                    .having(func.count() > 1)).all()
    s.close()
    assert dup == []
