"""데모 시나리오 러너 통합 테스트 (실제 anvil 체인, 어댑터 경로 그대로)."""
from __future__ import annotations

import time

import pytest

from app.chain import get_chain
from app.demo import runner
from tests.helpers import H


def wait_run(http, rid: str, until=("done", "failed", "paused"), timeout: float = 150.0) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        r = http.get(f"/api/demo/runs/{rid}").json()
        if r["status"] in until and not r["busy"]:
            return r
        time.sleep(0.5)
    pytest.fail("시나리오가 제한 시간 안에 끝나지 않았습니다")


def nxt(http, rid: str, count: int = 1):
    r = http.post(f"/api/demo/runs/{rid}/next", json={"count": count}, headers=H)
    assert r.status_code == 200, (r.status_code, r.text)
    return r


def test_demo_write_requires_admin_and_read_is_public(http):
    assert http.post("/api/demo/runs", json={"scenario": "B", "mode": "step"}).status_code == 401
    assert http.post("/api/demo/runs", json={"scenario": "B", "mode": "step"}, headers={"X-Admin-Token": "bad"}).status_code == 401
    c = http.get("/api/demo/config").json()
    assert [s["id"] for s in c["scenarios"]] == ["A", "B", "C"] and c["deposit"] == 200_000_000
    assert http.post("/api/demo/runs", json={"scenario": "Z", "mode": "auto"}, headers=H).status_code == 400


def test_only_one_run_at_a_time(http):
    runner._active.add("fake")
    try:
        assert http.post("/api/demo/runs", json={"scenario": "B", "mode": "step"}, headers=H).status_code == 409
    finally:
        runner._active.discard("fake")


def test_scenario_A_auto_ends_closed_with_all_money_back(http):
    chain = get_chain()
    land0 = chain.token.functions.balanceOf(chain.address("landlord")).call()
    rid = http.post("/api/demo/runs", json={"scenario": "A", "mode": "auto"}, headers=H).json()["id"]
    r = wait_run(http, rid)
    assert r["status"] == "done", r["error"]
    assert all(s["status"] == "ok" for s in r["steps"]), [(s["key"], s["status"], s["note"]) for s in r["steps"] if s["status"] != "ok"]
    assert r["progress"]["done"] == r["progress"]["total"]
    snap = r["snapshot"]
    assert snap["state"] == "Closed" and snap["balances"]["escrow"] == 0 and snap["rightsUnchanged"] is True
    # 임대인은 지급받은 보증금을 반환금으로 되돌려 넣었으므로 순증이 없다(돈은 임차인에게 돌아갔다)
    assert chain.token.functions.balanceOf(chain.address("landlord")).call() == land0 + runner.DEPOSIT - runner.DEPOSIT
    assert all(s["txHash"] for s in r["steps"] if s["key"] in ("create_escrow", "release", "move_out"))


def test_scenario_B_step_mode_blocks_release_then_refunds(http):
    chain = get_chain()
    land0 = chain.token.functions.balanceOf(chain.address("landlord")).call()
    rid = http.post("/api/demo/runs", json={"scenario": "B", "mode": "step"}, headers=H).json()["id"]

    r = http.get(f"/api/demo/runs/{rid}").json()
    assert r["status"] == "created" and r["progress"]["done"] == 0 and r["mode"] == "step"

    # 한 단계씩: 아직 아무것도 진행되지 않았다가 next 마다 1단계
    nxt(http, rid, 1)
    r = wait_run(http, rid)
    assert r["status"] == "paused" and r["progress"]["done"] == 1 and r["steps"][0]["status"] == "ok"
    assert r["steps"][1]["status"] == "pending"

    # 에스크로 예치 직후까지 진행: 돈은 임대인이 아니라 에스크로에 있다
    n_to_funded = [s["key"] for s in r["steps"]].index("guarantee")
    nxt(http, rid, n_to_funded - 1)
    r = wait_run(http, rid)
    assert r["snapshot"]["state"] == "Funded"
    assert r["snapshot"]["balances"]["escrow"] == runner.DEPOSIT
    assert chain.token.functions.balanceOf(chain.address("landlord")).call() == land0

    # 근저당 설정 단계: 권리 해시가 바뀐다
    keys = [s["key"] for s in r["steps"]]
    nxt(http, rid, keys.index("mortgage") - r["progress"]["done"] + 1)
    r = wait_run(http, rid)
    assert r["snapshot"]["rightsUnchanged"] is False
    assert r["context"]["rightsHashBefore"] != r["context"]["rightsHashAfter"]
    assert r["snapshot"]["rightsHashOnchain"] == r["context"]["rightsHashAfter"]

    # 지급 시도 → 차단(revert) → 환불
    nxt(http, rid, 1)
    r = wait_run(http, rid)
    blocked = next(s for s in r["steps"] if s["key"] == "release_blocked")
    assert blocked["status"] == "blocked" and blocked["revert"] == "rights changed"
    assert r["snapshot"]["balances"]["escrow"] == runner.DEPOSIT  # 차단 후에도 돈은 에스크로에 그대로

    nxt(http, rid, 1)
    r = wait_run(http, rid)
    assert r["status"] == "done", [(x["key"], x["status"]) for x in r["steps"]]
    assert r["snapshot"]["state"] == "Cancelled" and r["snapshot"]["balances"]["escrow"] == 0
    assert chain.token.functions.balanceOf(chain.address("landlord")).call() == land0  # 임대인은 한 푼도 못 받았다
    assert http.post(f"/api/demo/runs/{rid}/next", json={"count": 1}, headers=H).status_code == 409  # 끝난 실행


def test_scenario_C_subrogation(http):
    chain = get_chain()
    snap = chain.w3.provider.make_request("evm_snapshot", [])["result"]  # 시간 이동이 다른 테스트에 영향을 주지 않게
    try:
        tenant0 = chain.token.functions.balanceOf(chain.address("tenant")).call()
        rid = http.post("/api/demo/runs", json={"scenario": "C", "mode": "auto"}, headers=H).json()["id"]
        r = wait_run(http, rid, timeout=170)
        assert r["status"] == "done", r["error"]
        assert r["snapshot"]["state"] == "Subrogated" and r["snapshot"]["balances"]["escrow"] == 0
        # 임차인은 낸 보증금(예치로 빠져나감)을 HUG 대위변제로 되돌려 받았다
        assert chain.token.functions.balanceOf(chain.address("tenant")).call() == tenant0 + runner.DEPOSIT
        assert next(s for s in r["steps"] if s["key"] == "subrogate")["txHash"]
    finally:
        chain.w3.provider.make_request("evm_revert", [snap])


def test_run_is_persisted_and_listed(http):
    runs = http.get("/api/demo/runs").json()
    assert runs and {"id", "scenario", "status", "progress"} <= set(runs[0])
    assert http.get("/api/demo/runs/nope").status_code == 404


def test_demo_create_escrow_proxy(http):
    from tests.helpers import create_property, drain

    chain = get_chain()
    n = create_property(http)
    http.post("/mock/hug/eligibility", headers=H, json={"registry_no": n, "eligible": True})
    drain()
    now = chain.now()
    body = {"registry_no": n, "landlord": chain.address("landlord"), "tenant": chain.address("tenant"), "deposit": 1000,
            "balance_date": now + 100, "end_date": now + 1000, "doc_hash": "0x" + "ab" * 32}
    assert http.post("/api/demo/escrows", json=body).status_code == 401  # 관리자 토큰 필요
    r = http.post("/api/demo/escrows", json=body, headers=H)
    assert r.status_code == 200, r.text
    assert chain.factory.functions.isEscrow(r.json()["escrow"]).call() is True
    # 같은 매물에 진행 중 계약이 있으면 컨트랙트가 거부하고 사유를 돌려준다
    dup = http.post("/api/demo/escrows", json=body, headers=H)
    assert dup.status_code == 400 and "active contract exists" in dup.json()["detail"]
    assert http.post("/api/demo/escrows", json={**body, "doc_hash": "0x12"}, headers=H).status_code == 400
