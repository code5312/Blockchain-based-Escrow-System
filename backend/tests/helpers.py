"""통합 테스트 공용 헬퍼: 관리자 헤더, outbox 처리, 블록 생성, 거래(에스크로) 준비."""
from __future__ import annotations

import time
import uuid

from app.chain import get_chain
from app.db import session
from app.oracle import adapter
from app.rights import property_id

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


def create_property(c, n=None, owner="DEMO-OWNER-001"):
    n = n or rno()
    r = c.post("/mock/registry/properties", headers=H, json={"registry_no": n, "address": "가상 주소", "owner_id": owner})
    assert r.status_code == 200, r.text
    return n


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


