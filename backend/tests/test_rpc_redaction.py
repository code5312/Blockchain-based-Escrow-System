"""RPC URL 의 API 키가 예외·로그에 남지 않고, 공급자의 오류 본문은 보존되는지 확인한다(anvil 불필요)."""
from __future__ import annotations

import io
import json
import logging
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from web3 import Web3

from app.indexer.core import _is_range_error
from app.rpc import RpcError, SafeHTTPProvider, describe_error, install_log_redaction, redact

KEY = "SECRETkey_0123456789abcdef"
LIMIT_MSG = "Under the Free tier plan, you can make eth_getLogs requests with up to a 10 block range."


def _serve(status: int, message: str):
    class H(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "error": {"code": -32600, "message": message}}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _fail(url: str) -> Exception:
    w3 = Web3(SafeHTTPProvider(url, request_kwargs={"timeout": 5}, exception_retry_configuration=None))
    with pytest.raises(Exception) as ei:
        w3.eth.get_logs({"fromBlock": 0, "toBlock": 100})
    return ei.value


def _full_text(e: Exception) -> str:
    return str(e) + repr(e) + "".join(traceback.format_exception(e))


def test_http_error_hides_key_but_keeps_provider_message():
    srv = _serve(400, LIMIT_MSG)
    try:
        e = _fail(f"http://127.0.0.1:{srv.server_port}/v2/{KEY}")
    finally:
        srv.shutdown()
    assert KEY not in _full_text(e)
    assert "10 block range" in str(e)
    assert _is_range_error(e)


def test_rate_limit_is_not_treated_as_range_error():
    srv = _serve(429, "Your app has exceeded its compute units per second capacity.")
    try:
        e = _fail(f"http://127.0.0.1:{srv.server_port}/v2/{KEY}")
    finally:
        srv.shutdown()
    assert KEY not in _full_text(e)
    assert not _is_range_error(e)


def test_connection_error_hides_key_in_any_path_shape():
    # 포트 9(discard)에는 아무도 없다 → 연결 실패. /v2/ 형태가 아닌 경로의 키도 가려야 한다.
    e = _fail(f"http://127.0.0.1:9/rpc/{KEY}")
    assert KEY not in _full_text(e)


def test_redact_known_provider_url_shapes():
    for url in (f"https://eth-sepolia.g.alchemy.com/v2/{KEY}", f"https://sepolia.infura.io/v3/{KEY}"):
        out = redact(f"400 Client Error: Bad Request for url: {url}")
        assert KEY not in out and "***" in out


def test_log_output_is_redacted_including_traceback():
    install_log_redaction()
    buf = io.StringIO()
    h = logging.StreamHandler(buf)
    h.setFormatter(logging.Formatter("%(message)s"))
    lg = logging.getLogger("redaction-test")
    lg.addHandler(h)
    try:
        try:
            raise ValueError(f"boom https://eth-sepolia.g.alchemy.com/v2/{KEY}")
        except ValueError:
            lg.exception("failed url=%s", f"https://eth-sepolia.g.alchemy.com/v2/{KEY}")
    finally:
        lg.removeHandler(h)
    assert "failed" in buf.getvalue() and KEY not in buf.getvalue()


def test_public_alert_text_hides_network_details():
    raw = RpcError("RPC eth_getLogs 실패: ConnectionError: HTTPSConnectionPool(host='eth-sepolia.g.alchemy.com') 현재 연결은 중단되었습니다", 429)
    level, text = describe_error(raw)
    assert level == "WARN" and "alchemy" not in text and "ConnectionError" not in text and "429" in text
    level, text = describe_error(ValueError("boom"))
    assert level == "ERROR" and "ValueError: boom" in text  # RPC 가 아닌 오류는 원인을 그대로 보여 준다


def test_startup_scrub_hides_keys_already_stored_in_the_database():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.db import Alert, Base, DemoRun, Outbox, scrub_stored_secrets

    url = f"https://eth-sepolia.g.alchemy.com/v2/{KEY}"
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Alert(level="ERROR", source="indexer", message=f"인덱서 오류: HTTPError: 400 Client Error for url: {url}"))
        db.add(Alert(level="WARN", source="indexer", message="키 없는 알림"))
        db.add(Outbox(institution="hug", kind="ELIGIBILITY", payload={}, error=f"HTTPError: {url}"))
        db.add(DemoRun(id="r1", scenario="C", mode="auto", status="failed", error=f"fail {url}", steps=[{"note": f"boom {url}"}], ctx={}))
        db.commit()
        assert scrub_stored_secrets(db) == 4
        assert scrub_stored_secrets(db) == 0  # 두 번째는 바꿀 것이 없다
        dump = " ".join([a.message for a in db.query(Alert)] + [o.error for o in db.query(Outbox)] + [r.error + str(r.steps) for r in db.query(DemoRun)])
    assert KEY not in dump and "키 없는 알림" in dump
