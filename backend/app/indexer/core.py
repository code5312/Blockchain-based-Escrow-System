"""이벤트 인덱서 (설계서 8.4).

- Registry / Factory / (Factory 가 만든) 모든 Escrow / Token 이벤트를 읽어 DB 에 저장한다.
- 커서(마지막 처리 블록)를 DB 에 저장해, 재시작해도 놓친 블록부터 이어서 처리한다.
- 이벤트는 (tx_hash, log_index) 유일 제약으로 멱등 삽입 → 같은 구간을 다시 읽어도 중복되지 않는다.
- reorg 대비: (1) head - CONFIRMATIONS 까지만 처리, (2) 체크포인트 블록 해시를 저장해 불일치 시 공통 조상까지 롤백.
- eth_getLogs 가 범위 제한으로 실패하면 범위를 절반으로 줄여 재시도한다(공급자 제한은 확인 필요).
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from eth_utils import event_abi_to_log_topic
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session
from web3 import Web3
from web3._utils.events import get_event_data
from web3.exceptions import BlockNotFound

from ..chain import Chain, load_abi
from ..config import get_settings
from ..signing import recover
from ..db import Checkpoint, EscrowIndex, IndexedEvent, alert, meta_get, meta_set, session
from ..rpc import describe_error

log = logging.getLogger("safejeonse.indexer")
CURSOR_KEY = "indexer:cursor"
MAX_CHECKPOINTS = 256
# 공급자의 getLogs 범위 제한을 한 번 알아내면 이후 틱(새 Indexer 인스턴스)에서도 기억한다(매번 실패 후 재시도하지 않도록)
_learned: dict[str, int] = {}
JS_SAFE = 2**53


def _jsonable(v: Any) -> Any:
    if isinstance(v, bytes):
        return "0x" + v.hex()
    if isinstance(v, int) and not isinstance(v, bool):
        return v if abs(v) < JS_SAFE else str(v)  # JS 안전 정수 범위를 넘는 값은 문자열
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    return v


def _hexh(b: Any) -> str:
    return "0x" + bytes(b).hex()


class Indexer:
    def __init__(self, chain: Chain):
        self.chain = chain
        self.w3 = chain.w3
        self.s = get_settings()
        self._topics: dict[str, dict[bytes, dict]] = {}
        for kind, abi_name in (("registry", "PropertyRegistry"), ("factory", "EscrowFactory"), ("escrow", "JeonseEscrow"), ("token", "KRWDepositToken")):
            self._topics[kind] = {bytes(event_abi_to_log_topic(e)): e for e in load_abi(abi_name) if e["type"] == "event"}
        self.start_block = int(chain.deployment.get("deployBlock", 0))
        self._max_span = max(1, min(self.s.log_block_range, _learned.get("span", self.s.log_block_range)))

    # ---------------------------------------------------------------- 커서 / 체크포인트
    def cursor(self, db: Session) -> int:
        return int(meta_get(db, CURSOR_KEY, str(self.start_block - 1)))

    def _set_cursor(self, db: Session, n: int) -> None:
        meta_set(db, CURSOR_KEY, str(n))

    def _block_hash(self, number: int) -> str | None:
        try:
            return _hexh(self.w3.eth.get_block(number)["hash"])
        except BlockNotFound:
            return None

    def _rollback_if_reorged(self, db: Session) -> int | None:
        """저장한 체크포인트와 체인의 블록 해시가 다르면 공통 조상까지 되돌린다. 되돌렸으면 새 커서를 반환."""
        cps = list(db.scalars(select(Checkpoint).order_by(Checkpoint.number.desc())))
        if not cps:
            return None
        if self._block_hash(cps[0].number) == cps[0].hash:
            return None
        ancestor = self.start_block - 1  # 일치하는 체크포인트가 없으면 처음부터 다시 색인
        for cp in cps[1:]:
            if self._block_hash(cp.number) == cp.hash:
                ancestor = cp.number
                break
        removed = self._delete_after(db, ancestor)
        msg = f"reorg 감지: 블록 {ancestor} 이후 이벤트 {removed}건을 롤백하고 다시 색인합니다"
        log.warning(msg)
        alert(db, "WARN", "indexer", msg)
        db.commit()
        return ancestor

    def _delete_after(self, db: Session, number: int) -> int:
        n = db.execute(delete(IndexedEvent).where(IndexedEvent.block_number > number)).rowcount
        db.execute(delete(EscrowIndex).where(EscrowIndex.created_block > number))
        db.execute(delete(Checkpoint).where(Checkpoint.number > number))
        self._set_cursor(db, number)
        return n

    # ---------------------------------------------------------------- 로그 조회
    def _get_logs(self, lo: int, hi: int, addresses: list[str]) -> list[Any]:
        if not addresses:
            return []
        return list(self.w3.eth.get_logs({"fromBlock": lo, "toBlock": hi, "address": [Web3.to_checksum_address(a) for a in addresses]}))

    def _decode(self, kind: str, lg: Any) -> dict | None:
        abi = self._topics[kind].get(bytes(lg["topics"][0])) if lg["topics"] else None
        if abi is None:
            return None
        ev = get_event_data(self.w3.codec, abi, lg)
        return {"name": ev["event"], "args": {k: _jsonable(v) for k, v in ev["args"].items()}}

    def _known_escrows(self, db: Session) -> list[str]:
        return list(db.scalars(select(EscrowIndex.address)))

    def _escrow_from_creation_tx(self, tx_hash: str, args: dict[str, Any]) -> dict[str, Any]:
        """Factory.createEscrow 입력에서 계약 조건(잔금일·만기·문서 해시)을 복원한다."""
        try:
            tx = self.w3.eth.get_transaction(tx_hash)
            _, params = self.chain.factory.decode_function_input(tx["input"])
            return {"balance_date": int(params["balanceDate"]), "end_date": int(params["endDate"]), "doc_hash": _hexh(params["docHash"])}
        except Exception:  # noqa: BLE001 - 다른 컨트랙트가 대신 호출한 경우 등: 체인에서 직접 읽는다
            e = self.chain.escrow(args["escrow"])
            return {"balance_date": e.functions.balanceDate().call(), "end_date": e.functions.endDate().call(), "doc_hash": _hexh(e.functions.docHash().call())}

    def _recover_signer(self, tx_input: Any) -> str | None:
        """*BySig 호출의 calldata 에서 EIP-712 서명자를 복원한다. 이벤트에는 서명자가 없지만 calldata 에는 서명이 있다.
        릴레이어가 제출했더라도 '누가 기록했는가'(설계서 4장)를 오라클 주소로 남기기 위함."""
        try:
            fn, p = self.chain.registry.decode_function_input(tx_input)
        except Exception:  # noqa: BLE001 - 직접 호출·다른 컨트랙트 경유: 서명 없음
            return None
        name = fn.fn_name
        ch = self.chain
        try:
            if name in ("registerPropertyBySig", "updateRightsBySig"):
                primary = "PropertyRegistration" if name == "registerPropertyBySig" else "RightsUpdate"
                msg = {"propertyId": _hexh(p["id"]), "rightsHash": _hexh(p["h"]), "seniorDebt": int(p["debt"]), "receiptNo": int(p["receiptNo"])}
            elif name == "setTaxArrearsBySig":
                primary = "TaxUpdate"
                msg = {"landlord": p["landlord"], "arrears": bool(p["flag"]), "nonce": int(p["nonce"])}
            else:
                return None
            return Web3.to_checksum_address(recover(primary, msg, ch.chain_id, ch.registry.address, "0x" + bytes(p["sig"]).hex()))
        except Exception:  # noqa: BLE001
            return None

    # ---------------------------------------------------------------- 한 구간 처리
    def _process_range(self, db: Session, lo: int, hi: int) -> int:
        ch = self.chain
        raw: list[tuple[str, Any]] = []
        creations: list[tuple[Any, dict]] = []

        # 1) Registry / Factory / Token
        base = [ch.registry.address, ch.factory.address, ch.token.address]
        for lg in self._get_logs(lo, hi, base):
            addr = Web3.to_checksum_address(lg["address"])
            kind = "registry" if addr == ch.registry.address else "factory" if addr == ch.factory.address else "token"
            dec = self._decode(kind, lg)
            if dec is None:
                continue
            if kind == "factory" and dec["name"] == "EscrowCreated":
                creations.append((lg, dec))
            raw.append((kind, (lg, dec)))

        # 2) 새로 발견한 에스크로를 먼저 등록(같은 블록의 에스크로 이벤트도 잡기 위해)
        for lg, dec in creations:
            a = dec["args"]
            esc = Web3.to_checksum_address(a["escrow"])
            if db.get(EscrowIndex, esc):
                continue
            terms = self._escrow_from_creation_tx(_hexh(lg["transactionHash"]), {"escrow": esc})
            blk = self.w3.eth.get_block(lg["blockNumber"])
            db.add(EscrowIndex(
                address=esc, property_id=a["id"], landlord=Web3.to_checksum_address(a["landlord"]),
                tenant=Web3.to_checksum_address(a["tenant"]), deposit=int(a["deposit"]),
                created_block=lg["blockNumber"], created_at=int(blk["timestamp"]), **terms,
            ))
        db.flush()

        # 3) 에스크로 이벤트
        escrows = self._known_escrows(db)
        for lg in self._get_logs(lo, hi, escrows):
            dec = self._decode("escrow", lg)
            if dec:
                raw.append(("escrow", (lg, dec)))

        # 4) 저장 (블록 시각·전송자는 구간 내 캐시)
        blocks: dict[int, Any] = {}
        senders: dict[str, str] = {}
        signers: dict[str, str | None] = {}
        escrow_set = {e.lower() for e in escrows}
        rows: list[dict[str, Any]] = []
        for kind, (lg, dec) in raw:
            args = dec["args"]
            escrow_addr = None
            prop = None
            if kind == "escrow":
                escrow_addr = Web3.to_checksum_address(lg["address"])
            elif kind == "factory" and dec["name"] == "EscrowCreated":
                escrow_addr = Web3.to_checksum_address(args["escrow"])
                prop = args["id"]
            elif kind == "registry":
                prop = args.get("id")
            elif kind == "token":  # 에스크로가 관여한 Transfer 만 보관(Approval 등은 제외)
                if dec["name"] != "Transfer":
                    continue
                src, dst = str(args["from"]).lower(), str(args["to"]).lower()
                hit = src if src in escrow_set else dst if dst in escrow_set else None
                if not hit:
                    continue
                escrow_addr = Web3.to_checksum_address(hit)
            if kind == "escrow":
                prop = next((e.property_id for e in [db.get(EscrowIndex, escrow_addr)] if e), None)
            n = lg["blockNumber"]
            if n not in blocks:
                blocks[n] = self.w3.eth.get_block(n)
            txh = _hexh(lg["transactionHash"])
            if txh not in senders:
                tx = self.w3.eth.get_transaction(txh)
                senders[txh] = Web3.to_checksum_address(tx["from"])
                signers[txh] = self._recover_signer(tx["input"]) if kind == "registry" else None
            rows.append(dict(
                block_number=n, block_hash=_hexh(lg["blockHash"]), block_timestamp=int(blocks[n]["timestamp"]),
                tx_hash=txh, log_index=lg["logIndex"], tx_from=senders[txh], signer=signers[txh], contract=kind,
                address=Web3.to_checksum_address(lg["address"]), name=dec["name"], args=args,
                escrow_address=escrow_addr, property_id=prop,
            ))
        inserted = 0
        for r in sorted(rows, key=lambda x: (x["block_number"], x["log_index"])):
            stmt = sqlite_insert(IndexedEvent).values(**r).on_conflict_do_nothing(index_elements=["tx_hash", "log_index"]) \
                if db.bind.dialect.name == "sqlite" else None
            if stmt is not None:
                inserted += db.execute(stmt).rowcount
            else:  # Postgres 등: 존재 확인 후 삽입
                exists = db.scalar(select(IndexedEvent.id).where(IndexedEvent.tx_hash == r["tx_hash"], IndexedEvent.log_index == r["log_index"]))
                if not exists:
                    db.add(IndexedEvent(**r))
                    inserted += 1
        return inserted

    # ---------------------------------------------------------------- 동기화
    def sync_once(self, db: Session) -> int:
        """확정된 블록까지 처리한다. 새로 저장한 이벤트 수를 반환."""
        back = self._rollback_if_reorged(db)
        head = self.w3.eth.block_number
        safe = head - self.s.confirmations
        cur = back if back is not None else self.cursor(db)
        if cur > head:  # 체인이 더 짧아짐(되감김)인데 체크포인트가 없는 경우
            cur = self._delete_after(db, min(cur, max(head, self.start_block - 1)))
            db.commit()
        total = 0
        lo = cur + 1
        span = self._max_span
        while lo <= safe:
            hi = min(lo + span - 1, safe)
            try:
                n = self._process_range(db, lo, hi)
            except Exception as e:  # noqa: BLE001
                db.rollback()
                if hi > lo and _is_range_error(e):
                    span = max(1, (hi - lo + 1) // 2)  # 공급자 범위 제한 → 절반으로 줄여 재시도
                    self._max_span = _learned["span"] = span  # 학습: 다음 구간·다음 틱에서도 이 크기부터 시작
                    log.info("getLogs 범위 축소 → %s블록", span)
                    continue
                raise
            h = self._block_hash(hi)
            if h:
                db.merge(Checkpoint(number=hi, hash=h))
            self._set_cursor(db, hi)
            db.commit()
            self._trim_checkpoints(db)
            total += n
            lo = hi + 1
            span = min(span * 2, self._max_span)
        return total

    def _trim_checkpoints(self, db: Session) -> None:
        keep = db.scalars(select(Checkpoint.number).order_by(Checkpoint.number.desc()).limit(MAX_CHECKPOINTS)).all()
        if len(keep) == MAX_CHECKPOINTS:
            db.execute(delete(Checkpoint).where(Checkpoint.number < keep[-1]))
            db.commit()

    def status(self, db: Session) -> dict[str, Any]:
        head = self.w3.eth.block_number
        cur = self.cursor(db)
        return {
            "head": head, "cursor": cur, "confirmations": self.s.confirmations,
            "lag": max(0, head - self.s.confirmations - cur), "startBlock": self.start_block,
            "events": db.scalar(select(func.count()).select_from(IndexedEvent)),
            "escrows": db.scalar(select(func.count()).select_from(EscrowIndex)),
        }


def _is_range_error(e: Exception) -> bool:
    if getattr(e, "status", None) == 429:  # 요청 속도 제한은 범위를 줄여도 해결되지 않는다(다음 틱에 재시도)
        return False
    m = str(e).lower()
    return any(k in m for k in ("range", "limit", "too many", "exceed", "10000", "query returned more", "timeout", "block"))


class IndexerRunner:
    def __init__(self, chain_factory):
        self._chain_factory = chain_factory
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    def start(self) -> None:
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="event-indexer")

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            await self._task

    def _tick(self) -> None:
        idx = Indexer(self._chain_factory())
        db = session()
        try:
            n = idx.sync_once(db)
            if n:
                log.info("이벤트 %s건 색인", n)
        finally:
            db.close()

    async def _run(self) -> None:
        s = get_settings()
        while not self._stop.is_set():
            try:
                await asyncio.to_thread(self._tick)
            except Exception as e:  # noqa: BLE001 - 루프는 죽지 않는다
                log.exception("indexer tick failed")
                db = session()
                try:
                    level, text = describe_error(e)
                    alert(db, level, "indexer", f"인덱서 오류: {text}")
                    db.commit()
                finally:
                    db.close()
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=s.indexer_poll_seconds)
            except asyncio.TimeoutError:
                pass
