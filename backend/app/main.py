"""SafeJeonse 데모 백엔드. 목 기관 5개 + 오라클 어댑터 + 공개 검증 API. (데모, 실제 보증·금융 서비스 아님)"""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import verify
from .chain import get_chain
from .config import get_settings
from .db import init_db, scrub_stored_secrets, session
from .mock import bank, civil, hug, registry, tax
from .oracle import api as oracle_api
from .demo import api as demo_api
from .indexer import api as indexer_api
from .indexer.core import IndexerRunner
from .oracle.adapter import AdapterRunner
from .rpc import install_log_redaction, register_rpc_url

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
install_log_redaction()


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    init_db()
    register_rpc_url(s.rpc_url)
    db = session()
    try:
        scrubbed = scrub_stored_secrets(db)
    finally:
        db.close()
    if scrubbed:
        logging.getLogger("safejeonse").warning("저장된 기록 %s건에서 비밀값 패턴을 가렸습니다", scrubbed)
    runner = None
    if s.adapter_enabled:
        runner = AdapterRunner(get_chain)
        runner.start()
    indexer = None
    if s.indexer_enabled:
        indexer = IndexerRunner(get_chain)
        indexer.start()
    app.state.runner = runner
    yield
    if indexer:
        await indexer.stop()
    if runner:
        await runner.stop()


app = FastAPI(
    title="SafeJeonse Demo API",
    description="데모 전용. 목(mock) 기관 서비스와 오라클 어댑터. 실제 보증·금융 서비스가 아니며 실제 개인정보를 쓰지 않습니다.",
    version="0.1.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o],
    allow_methods=["*"],
    allow_headers=["*"],
)
for r in (registry.router, tax.router, civil.router, hug.router, bank.router, oracle_api.router, verify.router, indexer_api.router, demo_api.router):
    app.include_router(r)


@app.get("/api/health", tags=["상태"])
def health():
    return {"ok": True, "demo": True}


@app.get("/api/chain", tags=["상태"], summary="배포 정보·역할 주소(공개 주소만)")
def chain_info():
    c = get_chain()
    return {"chainId": c.chain_id, "deployment": c.deployment}
