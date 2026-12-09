"""SQLAlchemy 모델. 기본은 SQLite, DATABASE_URL 만 바꾸면 Postgres 로 전환된다."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

from .config import get_settings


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


def to_json(o: Any) -> str:
    return json.dumps(o, ensure_ascii=False, default=str)
