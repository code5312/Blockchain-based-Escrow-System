"""오라클 어댑터 (설계서 8.5).

- 기관 시스템의 변경(outbox)을 순서대로 읽어 기관 키로 서명해 체인에 기록한다.
- 등기소·국세청 메시지는 EIP-712 서명(ORACLE_SUBMIT_MODE=sig, 릴레이어가 제출) 또는 오라클 키 직접 전송(direct).
- receiptNo(등기)·nonce(국세청)는 단조 증가이며, 재전송·역순 메시지는 컨트랙트가 거부한다.
- 5분마다 Heartbeat 를 보내고, 실패하면 알림(alerts 테이블 + 로그)을 남긴다.
- 실패 분류: revert 는 영구 실패(재시도 무의미), 네트워크 오류는 재시도하며 같은 기관의 뒤 메시지를 막아 순서를 지킨다.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session
from web3 import Web3

from ..chain import Chain, RevertError
from ..config import get_settings
from ..db import Outbox, alert, meta_set, session, utcnow
from ..rpc import describe_error
from ..signing import sign

log = logging.getLogger("safejeonse.adapter")

HEARTBEAT_ROLES = ("registry_oracle", "tax_oracle")


def _b32(h: str) -> bytes:
    return bytes.fromhex(h.removeprefix("0x"))


# ---------------------------------------------------------------- 메시지별 실행기
def _exec_registry(chain: Chain, row: Outbox) -> dict[str, Any]:
    s = get_settings()
    p = row.payload
    pid, rh = _b32(p["propertyId"]), _b32(p["rightsHash"])
    debt, no = int(p["seniorDebt"]), int(p["receiptNo"])
    primary = "PropertyRegistration" if row.kind == "REGISTER" else "RightsUpdate"
    fn_name = "registerProperty" if row.kind == "REGISTER" else "updateRights"
    if s.oracle_submit_mode == "sig":
        msg = {"propertyId": p["propertyId"], "rightsHash": p["rightsHash"], "seniorDebt": debt, "receiptNo": no}
        sig = sign(s.key_for("registry_oracle"), primary, msg, chain.chain_id, chain.registry.address)
        fn = getattr(chain.registry.functions, fn_name + "BySig")(pid, rh, debt, no, bytes.fromhex(sig.removeprefix("0x")))
        res = chain.send("deployer", fn)  # 릴레이어가 제출. 기록 주체는 서명자(등기소 오라클)
        res["message"] = {**p, "type": primary, "signature": sig, "signer": chain.address("registry_oracle")}
    else:
        res = chain.send("registry_oracle", getattr(chain.registry.functions, fn_name)(pid, rh, debt, no))
        res["message"] = {**p, "type": primary, "submittedBy": chain.address("registry_oracle")}
    return res


def _exec_tax(chain: Chain, row: Outbox) -> dict[str, Any]:
    s = get_settings()
    p = row.payload
    landlord, flag, nonce = Web3.to_checksum_address(p["landlord"]), bool(p["arrears"]), int(p["nonce"])
    if s.oracle_submit_mode == "sig":
        msg = {"landlord": landlord, "arrears": flag, "nonce": nonce}
        sig = sign(s.key_for("tax_oracle"), "TaxUpdate", msg, chain.chain_id, chain.registry.address)
        fn = chain.registry.functions.setTaxArrearsBySig(landlord, flag, nonce, bytes.fromhex(sig.removeprefix("0x")))
        res = chain.send("deployer", fn)
        res["message"] = {**p, "signature": sig, "signer": chain.address("tax_oracle")}
    else:
        res = chain.send("tax_oracle", chain.registry.functions.setTaxArrears(landlord, flag))
        res["message"] = {**p, "submittedBy": chain.address("tax_oracle")}
    return res


def _exec_civil(chain: Chain, row: Outbox) -> dict[str, Any]:
    p = row.payload
    esc = chain.escrow(p["escrow"])
    fn = esc.functions.confirmOpposability(int(p["effectiveAt"])) if row.kind == "OPPOSABILITY" else esc.functions.recordMoveOut(int(p["at"]))
    return chain.send("civil_oracle", fn)


def _exec_hug(chain: Chain, row: Outbox) -> dict[str, Any]:
    p = row.payload
    if row.kind == "ELIGIBILITY":
        return chain.send("hug", chain.registry.functions.setEligibility(_b32(p["propertyId"]), bool(p["eligible"])))
    esc = chain.escrow(p["escrow"])
    if row.kind == "GUARANTEE_APPROVE":
        return chain.send("hug", esc.functions.approveGuarantee(_b32(p["certHash"])))
    if row.kind == "GUARANTEE_REJECT":
        return chain.send("hug", esc.functions.rejectGuarantee())
    if row.kind == "SUBROGATE":
        # 대위변제금은 HUG 가 에스크로에 allowance 를 줘야 이동한다(transferFrom)
        need = esc.functions.deposit().call()
        hug = chain.address("hug")
        if chain.token.functions.allowance(hug, esc.address).call() < need:
            chain.send("hug", chain.token.functions.approve(esc.address, need))
        return chain.send("hug", esc.functions.subrogate())
    raise RevertError(f"알 수 없는 HUG 메시지: {row.kind}")


def _exec_bank(chain: Chain, row: Outbox) -> dict[str, Any]:
    p = row.payload
    if row.kind == "MINT":
        return chain.send("bank", chain.token.functions.mint(Web3.to_checksum_address(p["to"]), int(p["amount"])))
    if row.kind == "BURN":
        return chain.send("bank", chain.token.functions.burn(Web3.to_checksum_address(p["from"]), int(p["amount"])))
    raise RevertError(f"알 수 없는 은행 메시지: {row.kind}")


EXECUTORS = {"registry": _exec_registry, "tax": _exec_tax, "civil": _exec_civil, "hug": _exec_hug, "bank": _exec_bank}


# ---------------------------------------------------------------- outbox 처리
def process_outbox(db: Session, chain: Chain, limit: int = 50) -> int:
    """대기 중인 메시지를 id 순서대로 처리하고 처리한 건수를 반환한다."""
    s = get_settings()
    rows = list(db.scalars(select(Outbox).where(Outbox.status == "pending").order_by(Outbox.id).limit(limit)))
    blocked: set[str] = set()  # 일시 오류가 난 기관은 순서 보존을 위해 이번 회차에서 뒤 메시지를 건너뛴다
    done = 0
    for row in rows:
        if row.institution in blocked:
            continue
        row.attempts += 1
        try:
            res = EXECUTORS[row.institution](chain, row)
            row.status, row.tx_hash, row.message, row.error = "sent", res["tx_hash"], res.get("message"), ""
            row.sent_at = utcnow()
            done += 1
            log.info("outbox#%s %s/%s sent %s", row.id, row.institution, row.kind, row.tx_hash)
        except RevertError as e:
            row.status, row.error = "failed", f"revert: {e}"
            alert(db, "ERROR", f"{row.institution}", f"outbox#{row.id} {row.kind} 영구 실패(revert): {e}")
            log.error("outbox#%s %s/%s reverted: %s", row.id, row.institution, row.kind, e)
        except Exception as e:  # noqa: BLE001 - 네트워크/RPC 등 일시 오류
            row.error = describe_error(e)[1]
            if row.attempts >= s.max_attempts:
                row.status = "failed"
                alert(db, "ERROR", row.institution, f"outbox#{row.id} {row.kind} {row.attempts}회 시도 후 실패: {row.error}")
            else:
                blocked.add(row.institution)
            log.warning("outbox#%s %s/%s transient error: %s", row.id, row.institution, row.kind, row.error)
        db.commit()
    return done


# ---------------------------------------------------------------- Heartbeat
def send_heartbeats(db: Session, chain: Chain) -> dict[str, bool]:
    """등기소·국세청 오라클이 각자 생존 신호를 보낸다. 실패하면 알림을 남긴다(release 는 fail-safe 로 막힌다)."""
    result: dict[str, bool] = {}
    for role in HEARTBEAT_ROLES:
        try:
            res = chain.send(role, chain.registry.functions.heartbeat())
            meta_set(db, f"heartbeat:{role}", f"{datetime.now(timezone.utc).isoformat()}|{res['tx_hash']}")
            meta_set(db, f"heartbeat_ok:{role}", "1")
            result[role] = True
            log.info("heartbeat %s ok %s", role, res["tx_hash"])
        except Exception as e:  # noqa: BLE001
            meta_set(db, f"heartbeat_ok:{role}", "0")
            level, text = describe_error(e)
            alert(db, level, "heartbeat", f"{role} Heartbeat 실패: {text}")
            log.error("heartbeat %s FAILED: %s", role, e)
            result[role] = False
        db.commit()
    return result


# ---------------------------------------------------------------- 백그라운드 실행기
class AdapterRunner:
    def __init__(self, chain_factory):
        self._chain_factory = chain_factory
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    def start(self) -> None:
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="oracle-adapter")

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            await self._task

    def _tick(self, beat_due: bool) -> None:
        chain = self._chain_factory()
        db = session()
        try:
            if beat_due:
                send_heartbeats(db, chain)
            process_outbox(db, chain)
        finally:
            db.close()

    async def _run(self) -> None:
        s = get_settings()
        last_beat = 0.0
        while not self._stop.is_set():
            beat_due = time.monotonic() - last_beat >= s.heartbeat_interval_seconds or last_beat == 0.0
            try:
                await asyncio.to_thread(self._tick, beat_due)
                if beat_due:
                    last_beat = time.monotonic()
            except Exception as e:  # noqa: BLE001 - 루프는 절대 죽지 않는다
                log.exception("adapter tick failed")
                db = session()
                try:
                    level, text = describe_error(e)
                    alert(db, level, "adapter", f"어댑터 루프 오류: {text}")
                    db.commit()
                finally:
                    db.close()
                if beat_due:  # 다음 회차에 Heartbeat 를 다시 시도
                    last_beat = 0.0
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=s.adapter_poll_seconds)
            except asyncio.TimeoutError:
                pass
