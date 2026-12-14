"""RPC 연결과 비밀값 가리기.

RPC URL 에는 API 키가 들어 있는데, requests/urllib3 의 예외 메시지는 URL 을 그대로 담는다.
그 문자열은 로그뿐 아니라 DB(알림·outbox·데모 단계 설명)를 거쳐 API 로도 나간다.
→ 예외가 만들어지는 지점(SafeHTTPProvider)에서 지우고, 로그 출력에서 한 번 더 지운다.
"""
from __future__ import annotations

import logging
import re
from urllib.parse import urlsplit

import requests
from web3 import Web3

_secrets: set[str] = set()
# 알려진 공급자 형태: .../v2/<key>(Alchemy), .../v3/<key>(Infura)
_KEY_IN_PATH = re.compile(r"(/v[23]/)[A-Za-z0-9_\-]{8,}")


def register_rpc_url(url: str) -> None:
    """URL 의 경로·쿼리·인증정보를 가릴 대상으로 등록한다(공급자마다 키 위치가 다르다)."""
    p = urlsplit(url)
    path = p.path + (f"?{p.query}" if p.query else "")
    _secrets.update(s for s in (path, path.rsplit("/", 1)[-1], p.password or "") if len(s) >= 8)


def redact(text: str) -> str:
    for s in sorted(_secrets, key=len, reverse=True):
        text = text.replace(s, "***")
    return _KEY_IN_PATH.sub(r"\1***", text)


class RpcError(requests.exceptions.RequestException):
    """비밀값을 제거한 RPC 통신 오류. 원래 예외는 연결하지 않는다(traceback 에 URL 이 남기 때문)."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class SafeHTTPProvider(Web3.HTTPProvider):
    def __init__(self, endpoint_uri: str, *args, **kwargs):
        register_rpc_url(endpoint_uri)
        super().__init__(endpoint_uri, *args, **kwargs)

    def make_request(self, method, params):
        try:
            return super().make_request(method, params)
        except requests.exceptions.HTTPError as e:
            res = e.response
            status = res.status_code if res is not None else None
            # 본문에는 공급자가 알려 주는 이유(예: getLogs 블록 범위 제한)가 들어 있다.
            body = res.text[:300] if res is not None else ""
            error = RpcError(redact(f"RPC {method} 실패: HTTP {status} {body}"), status)
        except requests.exceptions.RequestException as e:
            error = RpcError(redact(f"RPC {method} 실패: {type(e).__name__}: {e}"))
        raise error  # except 블록 밖에서 던져 __context__ 에 원래 예외가 남지 않게 한다


def describe_error(e: BaseException) -> tuple[str, str]:
    """(알림 수준, 공개 화면에 보여도 되는 설명). 네트워크 오류의 원문(호스트 이름, OS 메시지)은 서버 로그에만 남긴다."""
    if isinstance(e, RpcError):
        extra = f" (HTTP {e.status})" if e.status else ""
        return "WARN", f"RPC 연결 일시 오류{extra} - 자동으로 재시도합니다"
    return "ERROR", f"{type(e).__name__}: {e}"[:500]


def install_log_redaction() -> None:
    """모든 로그 출력(traceback 포함)에 redact 를 적용한다. 여러 번 불러도 한 번만 적용된다."""
    if getattr(logging.Formatter, "_redacting", False):
        return
    original = logging.Formatter.format

    def format(self, record):  # noqa: A001
        return redact(original(self, record))

    logging.Formatter.format = format  # type: ignore[method-assign]
    logging.Formatter._redacting = True  # type: ignore[attr-defined]
