"""SQLAlchemy 모델. 기본은 SQLite, DATABASE_URL 만 바꾸면 Postgres 로 전환된다."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

from .config import get_settings
from .rpc import redact


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


# ---------------------------------------------------------------- 등기소(목)
class Property(Base):
    __tablename__ = "properties"
    registry_no: Mapped[str] = mapped_column(String(64), primary_key=True)
    address: Mapped[str] = mapped_column(String(200))  # 가상 주소
    owner_id: Mapped[str] = mapped_column(String(64))  # 가상 소유자 식별자(실제 주민번호 아님)
    last_receipt_no: Mapped[int] = mapped_column(BigInteger, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    encumbrances: Mapped[list["Encumbrance"]] = relationship(back_populates="property", order_by="Encumbrance.receipt_no")


class Encumbrance(Base):
    __tablename__ = "encumbrances"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    registry_no: Mapped[str] = mapped_column(ForeignKey("properties.registry_no"))
    kind: Mapped[str] = mapped_column(String(32))
    max_amount: Mapped[int] = mapped_column(BigInteger)
    receipt_no: Mapped[int] = mapped_column(BigInteger)
    creditor: Mapped[str] = mapped_column(String(100), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    property: Mapped[Property] = relationship(back_populates="encumbrances")


# ---------------------------------------------------------------- 국세청(목)
class Taxpayer(Base):
    __tablename__ = "taxpayers"
    address: Mapped[str] = mapped_column(String(42), primary_key=True)
    arrears: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ---------------------------------------------------------------- 주민센터(목)
class MoveIn(Base):
    __tablename__ = "move_ins"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    escrow: Mapped[str] = mapped_column(String(42), index=True)
    tenant: Mapped[str] = mapped_column(String(42))
    moved_in_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    opposable_at: Mapped[int] = mapped_column(BigInteger)  # unix seconds
    moved_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# ---------------------------------------------------------------- HUG(목)
class GuaranteeRecord(Base):
    __tablename__ = "guarantees"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    escrow: Mapped[str] = mapped_column(String(42), index=True)
    decision: Mapped[str] = mapped_column(String(16))  # approved | rejected
    cert_no: Mapped[str] = mapped_column(String(64), default="")
    cert_hash: Mapped[str] = mapped_column(String(66), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ---------------------------------------------------------------- 은행(목) 코어뱅킹 원장
class LedgerEntry(Base):
    __tablename__ = "bank_ledger"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    address: Mapped[str] = mapped_column(String(42), index=True)
    delta: Mapped[int] = mapped_column(BigInteger)  # +입금(mint) / -출금(burn)
    kind: Mapped[str] = mapped_column(String(16))
    tx_hash: Mapped[str] = mapped_column(String(66), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ---------------------------------------------------------------- 오라클 어댑터
class Outbox(Base):
    """기관 시스템의 변경 사건(CDC 대역). 어댑터가 순서대로 읽어 서명·전송한다."""

    __tablename__ = "oracle_outbox"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    institution: Mapped[str] = mapped_column(String(16), index=True)  # registry|tax|civil|hug|bank
    kind: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)  # pending|sent|failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    tx_hash: Mapped[str] = mapped_column(String(66), default="")
    message: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)  # 서명된 메시지(감사용)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    level: Mapped[str] = mapped_column(String(8))
    source: Mapped[str] = mapped_column(String(32))
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Meta(Base):
    __tablename__ = "meta"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


# ---------------------------------------------------------------- 인덱서
class IndexedEvent(Base):
    """체인 이벤트 로그. (tx_hash, log_index)로 멱등 삽입한다."""

    __tablename__ = "indexed_events"
    __table_args__ = (
        UniqueConstraint("tx_hash", "log_index", name="uq_event_tx_log"),
        Index("ix_event_escrow", "escrow_address", "block_number", "log_index"),
        Index("ix_event_property", "property_id", "block_number", "log_index"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    block_number: Mapped[int] = mapped_column(BigInteger, index=True)
    block_hash: Mapped[str] = mapped_column(String(66))
    block_timestamp: Mapped[int] = mapped_column(BigInteger)
    tx_hash: Mapped[str] = mapped_column(String(66))
    log_index: Mapped[int] = mapped_column(Integer)
    tx_from: Mapped[str] = mapped_column(String(42))  # 트랜잭션 전송자(sig 모드에서는 릴레이어)
    signer: Mapped[str | None] = mapped_column(String(42), nullable=True)  # EIP-712 서명자 = 실제 기록 주체(복원 가능할 때)
    contract: Mapped[str] = mapped_column(String(16))  # registry|factory|escrow|token
    address: Mapped[str] = mapped_column(String(42))
    name: Mapped[str] = mapped_column(String(48), index=True)
    args: Mapped[dict[str, Any]] = mapped_column(JSON)
    escrow_address: Mapped[str | None] = mapped_column(String(42), nullable=True)
    property_id: Mapped[str | None] = mapped_column(String(66), nullable=True)


class EscrowIndex(Base):
    """Factory 가 만든 에스크로(=신뢰할 수 있는 에스크로). 생성 트랜잭션 입력에서 계약 조건을 복원한다."""

    __tablename__ = "escrow_index"
    address: Mapped[str] = mapped_column(String(42), primary_key=True)
    property_id: Mapped[str] = mapped_column(String(66), index=True)
    landlord: Mapped[str] = mapped_column(String(42), index=True)
    tenant: Mapped[str] = mapped_column(String(42), index=True)
    deposit: Mapped[int] = mapped_column(BigInteger)
    balance_date: Mapped[int] = mapped_column(BigInteger)
    end_date: Mapped[int] = mapped_column(BigInteger)
    doc_hash: Mapped[str] = mapped_column(String(66))
    created_block: Mapped[int] = mapped_column(BigInteger, index=True)
    created_at: Mapped[int] = mapped_column(BigInteger)


class Checkpoint(Base):
    """reorg 감지용 블록 해시 체크포인트."""

    __tablename__ = "index_checkpoints"
    number: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    hash: Mapped[str] = mapped_column(String(66))


# ---------------------------------------------------------------- 데모 시나리오 실행
class DemoRun(Base):
    __tablename__ = "demo_runs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    scenario: Mapped[str] = mapped_column(String(1))  # A | B | C
    mode: Mapped[str] = mapped_column(String(8))  # auto | step
    status: Mapped[str] = mapped_column(String(10), default="created")  # created|running|paused|done|failed
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    ctx: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ---------------------------------------------------------------- 엔진/세션
_engine = None
_Session: sessionmaker[Session] | None = None


def init_db(url: str | None = None):
    global _engine, _Session
    url = url or get_settings().database_url
    if url.startswith("sqlite:///") and ":memory:" not in url:
        from pathlib import Path

        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    kwargs: dict[str, Any] = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    _engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):

        @event.listens_for(_engine, "connect")
        def _pragma(dbapi_con, _):  # noqa: ANN001
            cur = dbapi_con.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=5000")
            cur.close()

    Base.metadata.create_all(_engine)
    _Session = sessionmaker(_engine, expire_on_commit=False)
    return _engine


def session() -> Session:
    assert _Session is not None, "init_db() 가 먼저 호출되어야 합니다"
    return _Session()


def get_db():
    s = session()
    try:
        yield s
    finally:
        s.close()


def meta_get(db: Session, key: str, default: str = "") -> str:
    row = db.get(Meta, key)
    return row.value if row else default


def meta_set(db: Session, key: str, value: str) -> None:
    row = db.get(Meta, key)
    if row:
        row.value = value
    else:
        db.add(Meta(key=key, value=value))


def alert(db: Session, level: str, source: str, message: str) -> None:
    db.add(Alert(level=level, source=source, message=message))


def scrub_stored_secrets(db: Session) -> int:
    """DB 에 이미 저장된 알림·오류 문구에서 RPC API 키를 가린다(공개 API 로 조회되는 필드). 바뀐 행 수를 반환.

    키를 가리는 수정이 들어가기 전에 쌓인 기록이 남아 있을 수 있어 시작할 때마다 점검한다.
    """
    changed = 0
    for model, col in ((Alert, "message"), (Outbox, "error"), (DemoRun, "error")):
        attr = getattr(model, col)
        for row in db.query(model).filter(attr.like("%/v2/%") | attr.like("%/v3/%")):
            new = redact(getattr(row, col) or "")
            if new != getattr(row, col):
                setattr(row, col, new)
                changed += 1
    for run in db.query(DemoRun):  # 단계별 설명(JSON)에도 오류 문구가 들어간다
        text = json.dumps(run.steps, ensure_ascii=False)
        if "/v2/" in text or "/v3/" in text:
            new = redact(text)
            if new != text:
                run.steps = json.loads(new)
                changed += 1
    db.commit()
    return changed


def to_json(o: Any) -> str:
    return json.dumps(o, ensure_ascii=False, default=str)
