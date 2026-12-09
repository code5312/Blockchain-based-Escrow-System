"""데모 시나리오 러너 (설계서 11장 시나리오 A/B/C).

서버가 역할별 데모 키로 전 과정을 대신 실행한다. 목 기관 → 오라클 어댑터 → 체인의 실제 경로를 그대로 탄다.
- auto: 끝까지 실행 / step: 발표용으로 한 단계씩(next 호출)
- 상태는 DB(DemoRun)에 저장되어 서버가 재시작돼도 이어갈 수 있다.
- 시나리오 B 의 '지급 차단'은 실제로 release 를 시도해 revert 사유를 보여 주며, 돈이 움직였다면 실패 처리한다.
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from eth_utils import keccak
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..chain import Chain, RevertError, get_chain
from ..config import get_settings
from ..db import DemoRun, Outbox, session
from ..mock import bank, civil, hug, registry, tax
from ..oracle import adapter
from ..rights import hx, property_id

log = logging.getLogger("safejeonse.demo")

DEPOSIT = 200_000_000  # 설계서 11.1: 보증금 2억 원
DOWN = 20_000_000  # 계약금 10%
MORTGAGE = 150_000_000  # 시나리오 B: 잔금일 근저당 1억 5천만 원
STATE_NAMES = ["Created", "Funded", "Active", "Closed", "Expired", "Cancelled", "Subrogated"]
LOCAL_CHAIN_IDS = {31337, 1337}
_lock = threading.Lock()
_active: set[str] = set()


class StepError(Exception):
    pass


# ---------------------------------------------------------------- 보조
def _outbox_max(db: Session) -> int:
    return max([r for r in db.scalars(select(Outbox.id).order_by(Outbox.id.desc()).limit(1))] or [0])


def _settle(db: Session, chain: Chain, since: int, timeout: float = 150.0) -> list[dict[str, Any]]:
    """since 이후 적재된 outbox 가 모두 체인에 반영될 때까지 기다린다(어댑터가 꺼져 있으면 직접 처리)."""
    s = get_settings()
    deadline = time.time() + timeout
    while True:
        if not s.adapter_enabled:
            adapter.process_outbox(db, chain)
        db.expire_all()
        rows = list(db.scalars(select(Outbox).where(Outbox.id > since).order_by(Outbox.id)))
        failed = [r for r in rows if r.status == "failed"]
        if failed:
            raise StepError(f"오라클 메시지 실패: {failed[0].kind}: {failed[0].error}")
        if rows and all(r.status == "sent" for r in rows):
            return [{"kind": r.kind, "txHash": r.tx_hash, "institution": r.institution} for r in rows]
        if time.time() > deadline:
            raise StepError("오라클 어댑터가 제한 시간 안에 처리하지 못했습니다")
        time.sleep(0.5)


def _wait_chain_time(chain: Chain, target: int, timeout: float = 600.0) -> None:
    """체인 시각이 target 에 도달할 때까지 기다린다. 로컬 anvil 은 블록을 만들어 시각을 갱신한다."""
    local = chain.chain_id in LOCAL_CHAIN_IDS
    deadline = time.time() + timeout
    while chain.now() < target:
        if time.time() > deadline:
            raise StepError("체인 시각이 목표에 도달하지 못했습니다")
        if local:
            chain.w3.provider.make_request("evm_mine", [])
        time.sleep(1)


def _tx(chain: Chain, role: str, fn) -> str:
    try:
        return chain.send(role, fn)["tx_hash"]
    except RevertError as e:
        raise StepError(f"컨트랙트 revert: {e}") from e


def _beat(db: Session, chain: Chain) -> None:
    res = adapter.send_heartbeats(db, chain)
    if not all(res.values()):
        raise StepError("오라클 Heartbeat 전송에 실패했습니다")


def _esc(chain: Chain, ctx: dict[str, Any]):
    return chain.escrow(ctx["escrow"])


# ---------------------------------------------------------------- 단계 구현 (ctx 만으로 동작 → 재시작 후 이어가기 가능)
def s_register(db, chain, ctx):
    n = f"DEMO-{ctx['scenario']}-{uuid.uuid4().hex[:8].upper()}"
    since = _outbox_max(db)
    snap = registry.create_property(registry.PropertyIn(registry_no=n, address="서울특별시 가상구 데모로 1 (가상 주소)", owner_id=f"DEMO-OWNER-{n[-4:]}"), db)
    out = _settle(db, chain, since)
    ctx.update(registryNo=n, propertyId=snap["propertyId"], rightsHashBefore=snap["rightsHash"])
    return {"note": f"등기부 개설, 권리 스냅샷 해시 기록 (선순위 채권 {snap['seniorDebt']:,}원)", "txHash": out[-1]["txHash"]}


def s_eligibility(db, chain, ctx):
    since = _outbox_max(db)
    hug.eligibility(hug.EligibilityIn(registry_no=ctx["registryNo"], eligible=True), db)
    return {"note": "HUG가 이 매물을 보증 가능으로 판정", "txHash": _settle(db, chain, since)[-1]["txHash"]}


def s_tax(db, chain, ctx):
    since = _outbox_max(db)
    tax.set_arrears(tax.ArrearsIn(landlord_address=chain.address("landlord"), arrears=False), db)
    return {"note": "국세청이 임대인의 체납 없음을 기록", "txHash": _settle(db, chain, since)[-1]["txHash"]}


def s_heartbeat(db, chain, ctx):
    _beat(db, chain)
    return {"note": "등기소·국세청 오라클이 생존 신호를 전송 (10분 이내여야 지급 가능)"}


def s_mint(db, chain, ctx):
    since = _outbox_max(db)
    bank.deposit(bank.AmountIn(address=chain.address("tenant"), amount=DEPOSIT), db)
    return {"note": f"임차인 예금 {DEPOSIT:,}원 입금 → 원화 예금토큰 발행", "txHash": _settle(db, chain, since)[-1]["txHash"]}


def s_create_escrow(db, chain, ctx):
    now = chain.now()
    balance = now + 60
    end = balance + 120  # 시연용 단기 만기. 실제 계약은 2년(설계서 11.1)
    pid = property_id(ctx["registryNo"])
    tx = _tx(chain, "broker", chain.factory.functions.createEscrow(
        pid, chain.address("landlord"), chain.address("tenant"), DEPOSIT, balance, end, keccak(text=f"contract:{ctx['registryNo']}")))
    esc = chain.factory.functions.activeEscrow(pid).call()
    ctx.update(escrow=esc, tenant=chain.address("tenant"), landlord=chain.address("landlord"), hug=chain.address("hug"), balanceDate=balance, endDate=end)
    return {"note": f"등록 중개사가 Factory로 에스크로 생성: {esc}", "txHash": tx}


def s_sign_landlord(db, chain, ctx):
    return {"note": "임대인이 계약서에 서명", "txHash": _tx(chain, "landlord", _esc(chain, ctx).functions.sign())}


def s_sign_tenant(db, chain, ctx):
    return {"note": "임차인이 계약서에 서명", "txHash": _tx(chain, "tenant", _esc(chain, ctx).functions.sign())}


def s_down_payment(db, chain, ctx):
    esc = _esc(chain, ctx)
    _tx(chain, "tenant", chain.token.functions.approve(esc.address, DEPOSIT))
    return {"note": f"임차인이 계약금 {DOWN:,}원을 에스크로에 예치 (임대인 계좌가 아님)", "txHash": _tx(chain, "tenant", esc.functions.depositFunds(DOWN))}


def s_balance_payment(db, chain, ctx):
    esc = _esc(chain, ctx)
    tx = _tx(chain, "tenant", esc.functions.depositFunds(DEPOSIT - DOWN))
    return {"note": f"잔금 {DEPOSIT - DOWN:,}원 예치 → 전액 예치되어 Funded", "txHash": tx}


def s_guarantee(db, chain, ctx):
    since = _outbox_max(db)
    hug.guarantee(hug.GuaranteeIn(escrow_address=ctx["escrow"], approve=True, cert_no=f"DEMO-CERT-{ctx['registryNo'][-6:]}"), db)
    return {"note": "HUG가 전세보증금 반환보증을 승인", "txHash": _settle(db, chain, since)[-1]["txHash"]}


def s_move_in(db, chain, ctx):
    since = _outbox_max(db)
    r = civil.move_in(civil.MoveInIn(escrow_address=ctx["escrow"], tenant_address=ctx["tenant"]), db)
    ctx["opposableAt"] = r["opposableAt"]
    return {"note": "임차인 전입신고·확정일자 → 주민센터 오라클이 대항력 발생 시각 기록 (원칙: 다음 날 0시, 데모: 짧게 단축)", "txHash": _settle(db, chain, since)[-1]["txHash"]}


def s_wait_opposable(db, chain, ctx):
    _wait_chain_time(chain, int(ctx["opposableAt"]))
    return {"note": "대항력 발생 시각 경과 (돈이 묶여 있던 시간)"}


def s_release(db, chain, ctx):
    _beat(db, chain)
    tx = _tx(chain, "deployer", _esc(chain, ctx).functions.release())  # 누구나 호출 가능
    return {"note": "권리 불변·체납 없음·보증 승인·대항력 확보·오라클 생존 → 임대인에게 보증금 지급, Active", "txHash": tx}


def s_return(db, chain, ctx):
    esc = _esc(chain, ctx)
    _tx(chain, "landlord", chain.token.functions.approve(esc.address, DEPOSIT))
    return {"note": "만기: 임대인이 반환금을 에스크로에 예치", "txHash": _tx(chain, "landlord", esc.functions.depositReturn())}


def s_move_out(db, chain, ctx):
    return {"note": "임차인이 퇴거를 확인 → 보증금 반환, Closed", "txHash": _tx(chain, "tenant", _esc(chain, ctx).functions.confirmMoveOut())}


def s_mortgage(db, chain, ctx):
    since = _outbox_max(db)
    snap = registry.add_encumbrance(ctx["registryNo"], registry.EncumbranceIn(kind="MORTGAGE", max_amount=MORTGAGE, creditor="가상저축은행"), db)
    out = _settle(db, chain, since)
    ctx["rightsHashAfter"] = snap["rightsHash"]
    return {"note": f"잔금일 당일 임대인이 저축은행 대출 {MORTGAGE:,}원, 근저당 설정 → 등기소 오라클이 RightsChanged 기록. 기존 절차라면 이 근저당이 대항력(다음 날 0시)보다 앞선다", "txHash": out[-1]["txHash"]}


def s_release_blocked(db, chain, ctx):
    """실제로 release 를 시도한다. revert 되어야 정상(blocked). 성공해 버리면 시나리오가 깨진 것이므로 실패 처리."""
    _beat(db, chain)
    try:
        chain.send("deployer", _esc(chain, ctx).functions.release())
    except RevertError as e:
        reason = str(e)
        if "rights changed" not in reason:
            raise StepError(f"예상과 다른 사유로 차단되었습니다: {reason}") from e
        return {"status": "blocked", "note": "release() 호출이 revert: rights changed. 임대인은 보증금을 받을 수 없다", "revert": "rights changed"}
    raise StepError("권리가 변동되었는데 지급이 실행되었습니다 (컨트랙트 결함)")


def s_refund(db, chain, ctx):
    tx = _tx(chain, "deployer", _esc(chain, ctx).functions.refund())  # 누구나 호출 가능, 돈은 임차인에게만
    return {"note": "refund() → 예치금 전액 임차인에게 환불, Cancelled (사유: 권리 변동)", "txHash": tx}


def s_fund_hug(db, chain, ctx):
    since = _outbox_max(db)
    bank.deposit(bank.AmountIn(address=ctx["hug"], amount=DEPOSIT), db)
    return {"note": "HUG 대위변제 재원 입금 → 토큰 발행", "txHash": _settle(db, chain, since)[-1]["txHash"]}


def s_wait_due(db, chain, ctx):
    esc = _esc(chain, ctx)
    grace = int(esc.functions.subrogationGrace().call())
    due = int(esc.functions.endDate().call()) + grace + 1
    if chain.now() >= due:
        return {"note": "이미 대위변제 가능 시점입니다"}
    if chain.chain_id in LOCAL_CHAIN_IDS:  # 로컬 체인: 시간을 되감을 수 없으니 앞으로 이동
        chain.w3.provider.make_request("evm_increaseTime", [due - chain.now() + 1])
        chain.w3.provider.make_request("evm_mine", [])
        return {"note": f"(로컬 체인) 시간을 만기+{grace // 86400 if grace >= 86400 else grace}{'일' if grace >= 86400 else '초'} 이후로 이동"}
    if grace > 900:
        raise StepError(f"컨트랙트 대위변제 유예가 {grace}초라 라이브로 기다릴 수 없습니다. 짧은 값(SUBROGATION_GRACE_SECONDS)으로 배포하세요")
    _wait_chain_time(chain, due)
    return {"note": f"만기+유예({grace}초) 경과를 기다렸습니다"}


def s_subrogate(db, chain, ctx):
    since = _outbox_max(db)
    hug.subrogate(hug.SubrogateIn(escrow_address=ctx["escrow"]), db)
    out = _settle(db, chain, since)
    return {"note": "만기+유예까지 미반환 → HUG가 임차인에게 보증금을 대신 지급 (구상채권 발생). 소송·청구 불필요", "txHash": out[-1]["txHash"]}


STEP_FUNCS: dict[str, Callable] = {
    "register": s_register, "eligibility": s_eligibility, "tax": s_tax, "heartbeat": s_heartbeat, "mint": s_mint,
    "create_escrow": s_create_escrow, "sign_landlord": s_sign_landlord, "sign_tenant": s_sign_tenant,
    "down_payment": s_down_payment, "balance_payment": s_balance_payment, "guarantee": s_guarantee, "move_in": s_move_in,
    "wait_opposable": s_wait_opposable, "release": s_release, "return": s_return, "move_out": s_move_out,
    "mortgage": s_mortgage, "release_blocked": s_release_blocked, "refund": s_refund, "fund_hug": s_fund_hug,
    "wait_due": s_wait_due, "subrogate": s_subrogate,
}

# (key, 제목, 행위자)
META = {
    "register": ("매물 등록", "등기소"), "eligibility": ("보증 가능 판정", "HUG"), "tax": ("체납 여부 기록", "국세청"),
    "heartbeat": ("오라클 생존 신호", "오라클"), "mint": ("보증금 예금토큰 발행", "은행"), "create_escrow": ("에스크로 계약 생성", "공인중개사"),
    "sign_landlord": ("임대인 서명", "임대인"), "sign_tenant": ("임차인 서명", "임차인"), "down_payment": ("계약금 예치", "임차인"),
    "balance_payment": ("잔금 예치", "임차인"), "guarantee": ("반환보증 승인", "HUG"), "move_in": ("전입신고·대항력 기록", "주민센터"),
    "wait_opposable": ("대항력 발생 대기", "체인"), "release": ("임대인에게 지급", "누구나"), "return": ("만기 반환금 예치", "임대인"),
    "move_out": ("퇴거 확인·반환", "임차인"), "mortgage": ("잔금일 근저당 설정", "등기소"), "release_blocked": ("지급 시도 → 차단", "누구나"),
    "refund": ("임차인에게 환불", "누구나"), "fund_hug": ("대위변제 재원 마련", "은행"), "wait_due": ("만기+유예 경과", "체인"),
    "subrogate": ("HUG 대위변제", "HUG"),
}
COMMON = ["register", "eligibility", "tax", "heartbeat", "mint", "create_escrow", "sign_landlord", "sign_tenant",
          "down_payment", "balance_payment", "guarantee", "move_in"]
SCENARIOS = {
    "A": COMMON + ["wait_opposable", "release", "return", "move_out"],
    "B": COMMON + ["mortgage", "release_blocked", "refund"],
    "C": COMMON + ["wait_opposable", "release", "fund_hug", "wait_due", "subrogate"],
}
TITLES = {"A": "정상 거래", "B": "잔금일 근저당 설정 시도", "C": "만기 미반환 → 대위변제"}


def _steps_template(scenario: str) -> list[dict[str, Any]]:
    return [{"key": k, "title": META[k][0], "actor": META[k][1], "status": "pending", "note": "", "txHash": None, "revert": None,
             "startedAt": None, "finishedAt": None} for k in SCENARIOS[scenario]]


# ---------------------------------------------------------------- 실행 관리
def create_run(scenario: str, mode: str) -> str:
    if scenario not in SCENARIOS or mode not in ("auto", "step"):
        raise ValueError("scenario 는 A|B|C, mode 는 auto|step")
    db = session()
    try:
        rid = uuid.uuid4().hex[:12]
        db.add(DemoRun(id=rid, scenario=scenario, mode=mode, status="created", steps=_steps_template(scenario), ctx={"scenario": scenario}))
        db.commit()
        return rid
    finally:
        db.close()


def start(run_id: str, count: int | None) -> bool:
    """count 단계(None=끝까지)를 백그라운드에서 실행. 이미 실행 중이면 False."""
    with _lock:
        if _active:
            return False
        _active.add(run_id)
    threading.Thread(target=_execute, args=(run_id, count), name=f"demo-{run_id}", daemon=True).start()
    return True


def is_busy() -> bool:
    with _lock:
        return bool(_active)


def _save(run: DemoRun, steps: list[dict[str, Any]], ctx: dict[str, Any] | None = None) -> None:
    """JSON 컬럼은 같은 객체를 제자리 수정 후 재대입하면 변경이 감지되지 않는다. 항상 새 복사본을 대입한다."""
    run.steps = [dict(s) for s in steps]
    if ctx is not None:
        run.ctx = dict(ctx)


def _execute(run_id: str, count: int | None) -> None:
    db = session()
    try:
        chain = get_chain()
        run = db.get(DemoRun, run_id)
        run.status = "running"
        db.commit()
        done = 0
        while count is None or done < count:
            run = db.get(DemoRun, run_id)
            steps = [dict(x) for x in run.steps]
            idx = next((i for i, s in enumerate(steps) if s["status"] == "pending"), None)
            if idx is None:
                break
            st = steps[idx]
            st["status"], st["startedAt"] = "running", datetime.now(timezone.utc).isoformat()
            _save(run, steps)
            db.commit()
            ctx = dict(run.ctx)
            try:
                res = STEP_FUNCS[st["key"]](db, chain, ctx)
                st["status"] = res.get("status", "ok")
                st["note"], st["txHash"], st["revert"] = res.get("note", ""), res.get("txHash"), res.get("revert")
            except StepError as e:
                st["status"], st["note"] = "failed", str(e)
                run = db.get(DemoRun, run_id)
                run.status, run.error = "failed", str(e)
                _save(run, steps, ctx)
                db.commit()
                return
            except Exception as e:  # noqa: BLE001
                log.exception("demo step failed")
                st["status"], st["note"] = "failed", f"{type(e).__name__}: {e}"[:400]
                run = db.get(DemoRun, run_id)
                run.status, run.error = "failed", st["note"]
                _save(run, steps, ctx)
                db.commit()
                return
            st["finishedAt"] = datetime.now(timezone.utc).isoformat()
            run = db.get(DemoRun, run_id)
            _save(run, steps, ctx)
            db.commit()
            done += 1
        run = db.get(DemoRun, run_id)
        run.status = "done" if all(s["status"] != "pending" for s in run.steps) else "paused"
        db.commit()
    finally:
        db.close()
        with _lock:
            _active.discard(run_id)


# ---------------------------------------------------------------- 조회용 체인 스냅샷
def snapshot(run: DemoRun) -> dict[str, Any]:
    """프론트 시각화용: 체인의 실제 값(잔액·상태·권리 해시)."""
    ctx = run.ctx
    if "escrow" not in ctx:
        return {}
    chain = get_chain()
    esc = chain.escrow(ctx["escrow"])
    tok = chain.token.functions
    pid = bytes.fromhex(ctx["propertyId"][2:])
    h = chain.registry.functions.props(pid).call()
    return {
        "escrow": ctx["escrow"], "state": STATE_NAMES[esc.functions.state().call()],
        "balances": {"escrow": tok.balanceOf(esc.address).call(), "tenant": tok.balanceOf(ctx["tenant"]).call(),
                     "landlord": tok.balanceOf(ctx["landlord"]).call(), "hug": tok.balanceOf(ctx["hug"]).call()},
        "rightsHashOnchain": hx(h[0]), "rightsSnapshot": hx(esc.functions.rightsSnapshot().call()),
        "rightsUnchanged": hx(h[0]) == hx(esc.functions.rightsSnapshot().call()),
        "guaranteed": esc.functions.guaranteed().call(), "opposableAt": esc.functions.opposableAt().call(),
        "chainTime": chain.now(),
    }


def view(run: DemoRun, with_snapshot: bool = True, busy: bool | None = None) -> dict[str, Any]:
    """busy 는 DB 를 읽기 **전에** 표본 추출해 넘겨야 한다. 스레드는 최종 커밋 뒤에 busy 를 해제하므로
    'busy=false 를 먼저 봤다면 이후 읽은 DB 는 최종 상태'가 보장된다(반대 순서면 낡은 진행도 + busy=false 모순이 생긴다)."""
    done = sum(1 for s in run.steps if s["status"] in ("ok", "blocked"))
    snap: dict[str, Any] = {}
    if with_snapshot:
        try:
            snap = snapshot(run)
        except Exception as e:  # noqa: BLE001
            snap = {"error": f"{type(e).__name__}"}
    return {
        "id": run.id, "scenario": run.scenario, "title": TITLES[run.scenario], "mode": run.mode, "status": run.status,
        "error": run.error or None, "progress": {"done": done, "total": len(run.steps)}, "steps": run.steps,
        "context": {k: v for k, v in run.ctx.items() if k in ("registryNo", "propertyId", "escrow", "tenant", "landlord", "hug",
                                                            "rightsHashBefore", "rightsHashAfter", "opposableAt", "balanceDate", "endDate")},
        "snapshot": snap, "deposit": DEPOSIT, "mortgage": MORTGAGE if run.scenario == "B" else None,
        "createdAt": run.created_at.isoformat(), "busy": is_busy() if busy is None else busy,
    }
