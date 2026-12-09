"""목 기관 공통: 관리자 인증, outbox 적재."""
from __future__ import annotations

import hmac
from typing import Any

from fastapi import Header, HTTPException
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import Outbox, meta_get, meta_set


def require_admin(x_admin_token: str | None = Header(default=None)) -> None:
    """데모 사건을 일으키는 쓰기 API 는 관리자 토큰이 있어야 한다(공개 배포 시 누구나 가스를 소진하지 못하게)."""
    expected = get_settings().admin_api_token.get_secret_value()
    if not x_admin_token or not hmac.compare_digest(x_admin_token.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="관리자 토큰이 필요합니다 (X-Admin-Token)")


def enqueue(db: Session, institution: str, kind: str, payload: dict[str, Any]) -> Outbox:
    """기관 시스템의 변경을 어댑터가 읽어 갈 outbox 에 적는다. 기관 DB 변경과 같은 트랜잭션에서 호출한다(CDC 대역)."""
    row = Outbox(institution=institution, kind=kind, payload=payload)
    db.add(row)
    return row


def next_counter(db: Session, key: str) -> int:
    n = int(meta_get(db, key, "0")) + 1
    meta_set(db, key, str(n))
    return n
