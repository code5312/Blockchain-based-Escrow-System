"""오라클 어댑터 + 목 기관 통합 테스트 (실제 anvil 체인)."""
from __future__ import annotations

import os
import time
import uuid

import pytest
from sqlalchemy import select

from app import config
from app import chain as chain_mod
from app.chain import RevertError, get_chain
from app.db import Alert, Outbox, session
from app.oracle import adapter
from app.rights import hx, property_id
from app.signing import recover

H = {"X-Admin-Token": "test-token"}
STATES = ["Created", "Funded", "Active", "Closed", "Expired", "Cancelled", "Subrogated"]


def rno() -> str:
    return "T-" + uuid.uuid4().hex[:10]


def drain() -> int:
    db = session()
    try:
        return adapter.process_outbox(db, get_chain())
    finally:
        db.close()


def mine(chain) -> None:
    chain.w3.provider.make_request("evm_mine", [])


@pytest.fixture(params=["sig", "direct"])
def client(app_env, http, request):
    """제출 방식(sig/direct)을 바꿔 가며 같은 TestClient 를 재사용한다."""
    os.environ["ORACLE_SUBMIT_MODE"] = request.param
    config.get_settings.cache_clear()
    chain_mod.reset_chain()
    http.submit_mode = request.param
    yield http
    os.environ.pop("ORACLE_SUBMIT_MODE", None)
    config.get_settings.cache_clear()
    chain_mod.reset_chain()


def create_property(c, n=None, owner="DEMO-OWNER-001"):
    n = n or rno()
    r = c.post("/mock/registry/properties", headers=H, json={"registry_no": n, "address": "가상 주소", "owner_id": owner})
    assert r.status_code == 200, r.text
    return n


# ---------------------------------------------------------------- 인증
def test_write_apis_require_admin_token(client):
    body = {"registry_no": rno(), "address": "x", "owner_id": "o"}
    assert client.post("/mock/registry/properties", json=body).status_code == 401
    assert client.post("/mock/registry/properties", json=body, headers={"X-Admin-Token": "wrong"}).status_code == 401
    assert client.get("/mock/registry/properties").status_code == 200  # 조회는 공개


# ---------------------------------------------------------------- 등기소 → 체인
def test_register_property_reaches_chain_with_signed_message(client):
    chain = get_chain()
    n = create_property(client)
    cert = client.get(f"/mock/registry/properties/{n}/certificate").json()
    assert drain() == 1

    exists = chain.registry.functions.props(property_id(n)).call()
    assert exists[4] is True
    assert hx(exists[0]) == cert["rightsHash"]

    db = session()
    row = db.scalars(select(Outbox).where(Outbox.institution == "registry")).all()[-1]
    db.close()
    assert row.status == "sent" and row.tx_hash
    assert row.message["rightsHash"] == cert["rightsHash"]
    if client.submit_mode == "sig":  # 서명자가 등기소 오라클임을 체인 도메인으로 복원해 확인
        msg = {"propertyId": row.message["propertyId"], "rightsHash": row.message["rightsHash"],
               "seniorDebt": row.message["seniorDebt"], "receiptNo": row.message["receiptNo"]}
        signer = recover("PropertyRegistration", msg, chain.chain_id, chain.registry.address, row.message["signature"])
        assert signer == chain.address("registry_oracle")


def test_mortgage_changes_onchain_hash_and_stale_certificate_fails_verification(client):
    n = create_property(client)
    drain()
    old_cert = client.get(f"/mock/registry/properties/{n}/certificate").json()

    r = client.post(f"/mock/registry/properties/{n}/encumbrances", headers=H, json={"kind": "MORTGAGE", "max_amount": 150_000_000})
    assert r.status_code == 200
    assert drain() == 1
    new_cert = client.get(f"/mock/registry/properties/{n}/certificate").json()
    assert new_cert["rightsHash"] != old_cert["rightsHash"]
    assert new_cert["seniorDebt"] == 150_000_000

    def verify(cert, **extra):
        body = {k: cert[k] for k in ("registryNo", "ownerIdHash", "lastReceiptNo", "encumbrances")}
        return client.post("/api/verify/rights", json={**body, **extra}).json()

    fresh = verify(new_cert, registrySignature=new_cert["registrySignature"])
    assert fresh["matches"] is True and fresh["seniorDebtMatches"] is True
    assert fresh["signature"]["isRegistryOracle"] is True

    stale = verify(old_cert)
    assert stale["matches"] is False
    assert "낮습니다" in stale["diagnosis"]

    # 근저당을 숨긴 열람본(권리 목록을 비움)은 일치하지 않는다
    hidden = {**new_cert, "encumbrances": []}
    assert verify(hidden)["matches"] is False


def test_verification_uses_only_input_and_chain_not_oracle_db(client):
    """등기소 DB 와 무관하게 입력값만으로 계산해 체인과 일치해야 한다(공개 검증의 핵심)."""
    n = create_property(client)
    client.post(f"/mock/registry/properties/{n}/encumbrances", headers=H, json={"kind": "SEIZURE", "max_amount": 777})
    drain()
    cert = client.get(f"/mock/registry/properties/{n}/certificate").json()
    body = {k: cert[k] for k in ("registryNo", "ownerIdHash", "lastReceiptNo", "encumbrances")}
    assert client.post("/api/verify/rights", json=body).json()["matches"] is True
    body["lastReceiptNo"] += 1  # 한 글자라도 다르면 불일치
    assert client.post("/api/verify/rights", json=body).json()["matches"] is False


def test_verify_unknown_property_and_fake_escrow(client):
    body = {"registryNo": "NOPE", "ownerIdHash": "0x" + "00" * 32, "lastReceiptNo": 1, "encumbrances": []}
    r = client.post("/api/verify/rights", json=body).json()
    assert r["matches"] is False and "등록되지 않은" in r["diagnosis"]
    n = create_property(client)
    drain()
    cert = client.get(f"/mock/registry/properties/{n}/certificate").json()
    body = {k: cert[k] for k in ("registryNo", "ownerIdHash", "lastReceiptNo", "encumbrances")}
    r = client.post("/api/verify/rights", json={**body, "escrowAddress": "0x" + "ab" * 20})
    assert r.status_code == 400  # Factory 가 만들지 않은 주소는 신뢰하지 않는다(설계서 8.6)


# ---------------------------------------------------------------- 국세청
def test_tax_arrears_nonce_monotonic_and_replay_fails(client):
    chain = get_chain()
    landlord = chain.address("landlord")
    assert client.post("/mock/tax/arrears", headers=H, json={"landlord_address": landlord, "arrears": True}).json()["nonce"] >= 1
    drain()
    assert chain.registry.functions.taxArrears(landlord).call() is True
    client.post("/mock/tax/arrears", headers=H, json={"landlord_address": landlord, "arrears": False})
    drain()
    assert chain.registry.functions.taxArrears(landlord).call() is False

    if client.submit_mode == "sig":
        # 옛 nonce 로 '체납=true' 메시지가 뒤늦게 도착해도 최신 상태를 덮어쓸 수 없다
        db = session()
        db.add(Outbox(institution="tax", kind="TAX", payload={"type": "TaxUpdate", "landlord": landlord, "arrears": True, "nonce": 1}))
        db.commit()
        db.close()
        drain()
        db = session()
        last = db.scalars(select(Outbox).where(Outbox.institution == "tax").order_by(Outbox.id.desc())).first()
        alerts = db.scalars(select(Alert)).all()
        db.close()
        assert last.status == "failed" and "stale" in last.error
        assert any("stale" in a.message for a in alerts)
        assert chain.registry.functions.taxArrears(landlord).call() is False


# ---------------------------------------------------------------- 실패 처리
def test_revert_is_permanent_and_does_not_block_later_messages(client):
    n = create_property(client)
    drain()
    db = session()
    # receiptNo 가 낮은(역순) 메시지 → revert, 이어서 정상 메시지
    p = client.get(f"/mock/registry/properties/{n}").json()
    stale_payload = {"type": "RightsUpdate", "propertyId": p["propertyId"], "registryNo": n, "receiptNo": 1,
                     "encumbrances": [], "seniorDebt": 0, "rightsHash": p["rightsHash"]}
    db.add(Outbox(institution="registry", kind="RIGHTS_UPDATE", payload=stale_payload))
    db.commit()
    db.close()
    client.post(f"/mock/registry/properties/{n}/encumbrances", headers=H, json={"kind": "MORTGAGE", "max_amount": 1})
    assert drain() == 1  # 정상 메시지만 성공
    db = session()
    rows = db.scalars(select(Outbox).where(Outbox.institution == "registry").order_by(Outbox.id.desc()).limit(2)).all()
    db.close()
    assert {r.status for r in rows} == {"failed", "sent"}
    assert any("stale" in r.error for r in rows if r.status == "failed")


def test_transient_error_blocks_stream_and_preserves_order(client, monkeypatch):
    n = create_property(client)
    client.post(f"/mock/registry/properties/{n}/encumbrances", headers=H, json={"kind": "MORTGAGE", "max_amount": 1})
    client.post(f"/mock/registry/properties/{n}/encumbrances", headers=H, json={"kind": "SEIZURE", "max_amount": 2})

    real = adapter.EXECUTORS["registry"]
    calls = {"n": 0}

    def flaky(chain, row):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("rpc down")
        return real(chain, row)

    monkeypatch.setitem(adapter.EXECUTORS, "registry", flaky)
    assert drain() == 0
    db = session()
    pend = db.scalars(select(Outbox).where(Outbox.institution == "registry", Outbox.status == "pending").order_by(Outbox.id)).all()
    db.close()
    assert len(pend) == 3 and pend[0].attempts == 1 and all(p.attempts == 0 for p in pend[1:])  # 뒤 메시지는 시도조차 안 함

    assert drain() == 3  # 복구 후 순서대로 전부 반영
    chain = get_chain()
    assert chain.registry.functions.props(property_id(n)).call()[2] == 3  # lastReceiptNo


# ---------------------------------------------------------------- Heartbeat
def test_heartbeat_makes_registry_fresh_and_failure_raises_alert(client, monkeypatch):
    chain = get_chain()
    db = session()
    assert adapter.send_heartbeats(db, chain) == {"registry_oracle": True, "tax_oracle": True}
    assert chain.registry.functions.isFresh().call() is True
    st = client.get("/api/oracle/status").json()
    assert st["isFresh"] is True and st["oracles"]["registry_oracle"]["lastOk"] is True

    def boom(*a, **k):
        raise ConnectionError("rpc down")

    monkeypatch.setattr(chain, "send", boom)
    assert adapter.send_heartbeats(db, chain) == {"registry_oracle": False, "tax_oracle": False}
    alerts = [a.message for a in db.scalars(select(Alert)).all()]
    db.close()
    assert sum("Heartbeat 실패" in m for m in alerts) >= 2
    monkeypatch.undo()
    assert any("Heartbeat" in a["message"] for a in client.get("/api/oracle/alerts").json())


def test_oracle_stale_after_ttl_blocks_release(client):
    """TTL 을 넘기면 isFresh 가 false → release 불가(fail-safe). anvil 시간을 TTL 너머로 이동해 확인."""
    chain = get_chain()
    db = session()
    adapter.send_heartbeats(db, chain)
    db.close()
    ttl = chain.registry.functions.heartbeatTtl().call()
    chain.w3.provider.make_request("evm_increaseTime", [ttl + 5])
    mine(chain)
    assert chain.registry.functions.isFresh().call() is False
    db = session()
    adapter.send_heartbeats(db, chain)
    db.close()
    assert chain.registry.functions.isFresh().call() is True


# ---------------------------------------------------------------- 시나리오 A/B (목 기관 → 어댑터 → 체인)
DEPOSIT = 1_000_000


def make_deal(c):
    chain = get_chain()
    n = create_property(c)
    c.post("/mock/hug/eligibility", headers=H, json={"registry_no": n, "eligible": True})
    drain()
    db = session()
    adapter.send_heartbeats(db, chain)
    db.close()

    pid = property_id(n)
    now = chain.now()
    landlord, tenant = chain.address("landlord"), chain.address("tenant")
    chain.send("broker", chain.factory.functions.createEscrow(pid, landlord, tenant, DEPOSIT, now + 86400, now + 86400 * 730, b"\x01" * 32))
    esc_addr = chain.factory.functions.activeEscrow(pid).call()
    esc = chain.escrow(esc_addr)
    chain.send("landlord", esc.functions.sign())
    chain.send("tenant", esc.functions.sign())

    c.post("/mock/bank/deposit", headers=H, json={"address": tenant, "amount": DEPOSIT})
    drain()
    chain.send("tenant", chain.token.functions.approve(esc_addr, DEPOSIT))
    chain.send("tenant", esc.functions.depositFunds(DEPOSIT))

    c.post("/mock/hug/guarantee", headers=H, json={"escrow_address": esc_addr, "approve": True})
    c.post("/mock/civil/move-in", headers=H, json={"escrow_address": esc_addr, "tenant_address": tenant})
    drain()
    time.sleep(2.2)  # 대항력 시각(데모: 전입 후 1초) 경과
    mine(chain)
    return n, esc, landlord, tenant


def test_scenario_A_normal_path_via_mock_institutions(client):
    chain = get_chain()
    n, esc, landlord, tenant = make_deal(client)
    assert STATES[esc.functions.state().call()] == "Funded"
    db = session()
    adapter.send_heartbeats(db, chain)
    db.close()
    before = chain.token.functions.balanceOf(landlord).call()
    chain.send("deployer", esc.functions.release())  # 누구나 호출 가능
    assert STATES[esc.functions.state().call()] == "Active"
    assert chain.token.functions.balanceOf(landlord).call() == before + DEPOSIT


def test_scenario_B_mortgage_on_balance_day_blocks_release_then_refund(client):
    chain = get_chain()
    landlord0 = chain.token.functions.balanceOf(chain.address("landlord")).call()  # 지갑은 시나리오 간 공유되므로 변화량으로 비교
    tenant0 = chain.token.functions.balanceOf(chain.address("tenant")).call()
    n, esc, landlord, tenant = make_deal(client)
    # 잔금일 당일 근저당 설정 → 등기소 접수 → 어댑터가 체인에 반영
    client.post(f"/mock/registry/properties/{n}/encumbrances", headers=H, json={"kind": "MORTGAGE", "max_amount": 150_000_000})
    assert drain() == 1
    db = session()
    adapter.send_heartbeats(db, chain)
    db.close()

    with pytest.raises(RevertError, match="rights changed"):
        chain.send("deployer", esc.functions.release())
    assert chain.token.functions.balanceOf(landlord).call() == landlord0  # 임대인은 한 푼도 못 받는다

    chain.send("deployer", esc.functions.refund())
    assert STATES[esc.functions.state().call()] == "Cancelled"
    assert chain.token.functions.balanceOf(tenant).call() == tenant0 + DEPOSIT  # 입금(mint)한 보증금 전액 환불
    assert chain.token.functions.balanceOf(esc.address).call() == 0

    # 체인에 남은 기록: 누가(등기소 오라클) 언제 권리를 바꿨는지
    ev = chain.registry.events.RightsChanged().get_logs(from_block=0, argument_filters={"id": property_id(n)})
    assert len(ev) >= 1


def test_bank_withdraw_requires_holder_allowance_and_ledger_balance(client):
    from eth_account import Account

    chain = get_chain()
    tenant = Account.create().address  # 다른 테스트와 원장을 공유하지 않도록 새 주소 사용
    assert client.post("/mock/bank/withdraw", headers=H, json={"address": tenant, "amount": 1}).status_code == 400
    client.post("/mock/bank/deposit", headers=H, json={"address": tenant, "amount": 500})
    drain()
    assert client.get(f"/mock/bank/accounts/{tenant}").json()["ledgerBalance"] >= 500
    client.post("/mock/bank/withdraw", headers=H, json={"address": tenant, "amount": 100})
    drain()  # 보유자 allowance 가 없어 소각은 revert → 알림
    db = session()
    last = db.scalars(select(Outbox).where(Outbox.institution == "bank").order_by(Outbox.id.desc())).first()
    db.close()
    assert last.status == "failed"
