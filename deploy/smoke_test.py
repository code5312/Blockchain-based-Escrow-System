"""배포 후 스모크 테스트: 시나리오 A(정상 거래)를 실제 테스트넷에서 끝까지 실행하고 결과를 검증한다.

백엔드가 Sepolia 를 바라보며 실행 중이어야 한다(로컬 또는 Fly/Railway). 관리자 토큰은 인자 대신 환경변수 SMOKE_ADMIN_TOKEN 으로 받는다.
사용: SMOKE_ADMIN_TOKEN=... python deploy/smoke_test.py --api https://<backend> [--scenario A]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _common  # noqa: F401  (stdout UTF-8)

EXPECT_FINAL = {"A": "Closed", "B": "Cancelled", "C": "Subrogated"}


def call(api: str, path: str, token: str | None = None, body: dict | None = None) -> dict:
    req = urllib.request.Request(api.rstrip("/") + path, method="POST" if body is not None else "GET",
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"content-type": "application/json", **({"X-Admin-Token": token} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise SystemExit(f"HTTP {e.code} {path}: {e.read().decode()[:300]}") from e


def check_result(run: dict, scenario: str) -> list[str]:
    """실행 결과를 검증하고 문제 목록을 반환한다(빈 목록 = 성공)."""
    problems: list[str] = []
    if run["status"] != "done":
        problems.append(f"실행이 완료되지 않았습니다: status={run['status']} error={run.get('error')}")
    bad = [s["key"] for s in run["steps"] if s["status"] not in ("ok", "blocked")]
    if bad:
        problems.append(f"성공하지 않은 단계: {bad}")
    snap = run.get("snapshot", {})
    want = EXPECT_FINAL[scenario]
    if snap.get("state") != want:
        problems.append(f"최종 상태가 {want} 이어야 하는데 {snap.get('state')}")
    if snap.get("balances", {}).get("escrow") != 0:
        problems.append("종료 후 에스크로에 토큰이 남아 있습니다")
    if scenario == "B" and not any(s["key"] == "release_blocked" and s["status"] == "blocked" for s in run["steps"]):
        problems.append("시나리오 B 에서 지급이 차단되지 않았습니다")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", required=True)
    ap.add_argument("--scenario", default="A", choices=["A", "B", "C"])
    ap.add_argument("--timeout", type=int, default=1200)
    a = ap.parse_args()
    token = os.environ.get("SMOKE_ADMIN_TOKEN")
    if not token:
        print("SMOKE_ADMIN_TOKEN 환경변수가 필요합니다", file=sys.stderr)
        return 2
    cfg = call(a.api, "/api/demo/config")
    print(f"체인 {cfg['chainId']} · 시나리오 {a.scenario} 시작")
    rid = call(a.api, "/api/demo/runs", token, {"scenario": a.scenario, "mode": "auto"})["id"]
    t0, seen = time.time(), 0
    while time.time() - t0 < a.timeout:
        run = call(a.api, f"/api/demo/runs/{rid}")
        for s in run["steps"][seen:]:
            if s["status"] in ("ok", "blocked", "failed"):
                print(f"  [{s['status']:>7}] {s['title']}  {('tx ' + s['txHash']) if s.get('txHash') else ''}")
                seen += 1
            else:
                break
        if run["status"] in ("done", "failed") and not run["busy"]:
            break
        time.sleep(3)
    else:
        print("제한 시간 초과", file=sys.stderr)
        return 1
    problems = check_result(run, a.scenario)
    ctx = run["context"]
    print(f"\n에스크로: {ctx.get('escrow')}  상태: {run['snapshot'].get('state')}  소요 {int(time.time() - t0)}초")
    if problems:
        print("스모크 테스트 실패:\n  - " + "\n  - ".join(problems), file=sys.stderr)
        return 1
    print("스모크 테스트 통과")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
