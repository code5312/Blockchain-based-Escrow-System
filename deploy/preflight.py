"""배포 전 체크리스트. 모든 항목을 통과해야 deploy_sepolia.py 가 진행된다.

값(키·토큰)은 절대 출력하지 않고 '설정됨/누락/플레이스홀더/약함'만 표시한다.
사용: python deploy/preflight.py [--offline] [--run-tests] [--target-balance-check]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import (DEFAULT_MIN_ETH, MIN_BALANCE_ETH, ROLES, ROOT, SEPOLIA_CHAIN_ID, foundry, is_placeholder, load_env, role_addresses,
                     run, web3_for)

# 저장소에 커밋되어도 되는 64자리 hex(교차 언어 골든 벡터, 공개 해시)
ALLOWED_HEX64 = {
    "97133e33f84b7c44a082b63de77119eaac62594e597b8c01258c4a9f02ec176b",
    "01fb69dd18128ac5e2c0f8993b60c207d1dfe3ab7f1b04b724a5b1cab67f9d26",
}
SKIP_SUFFIX = {".png", ".jpg", ".ico", ".lock", ".json"}  # ABI/lock 파일은 별도 취급
Result = tuple[str, bool, str]  # (항목, 통과, 설명)


def scan_tracked_secrets(files: list[str], read=lambda p: Path(p).read_text(encoding="utf-8", errors="ignore")) -> list[str]:
    """추적 중인 파일에서 개인키 형태를 찾는다. 반환: 문제 설명 목록."""
    problems: list[str] = []
    for f in files:
        name = Path(f).name
        if name == ".env" or (name.startswith(".env.") and name != ".env.example") or f.endswith((".pem", ".key")):
            problems.append(f"비밀 파일이 추적 중: {f}")
            continue
        if Path(f).suffix in SKIP_SUFFIX and not f.endswith("package.json"):
            continue
        try:
            text = read(f)
        except OSError:
            continue
        for m in re.finditer(r"(?:PRIVATE_KEY|private_key|privateKey)\s*[=:]\s*[\"']?(0x[0-9a-fA-F]{64})", text):
            problems.append(f"개인키 대입으로 보이는 값: {f}")
        for m in re.finditer(r"\b0x([0-9a-fA-F]{64})\b", text):
            h = m.group(1).lower()
            # 반복 패턴(0x11..11, 0xab..ab)과 허용 목록, 바이트코드는 제외
            if h in ALLOWED_HEX64 or len(set(h[i:i + 2] for i in range(0, 64, 2))) == 1 or h.startswith(("6080", "6040")):
                continue
            if re.search(r"(PRIVATE|SECRET|KEY)", text[max(0, m.start() - 60):m.start()], re.I):
                problems.append(f"키로 보이는 64자리 hex: {f}")
    return problems


def check_env(env: dict[str, str], offline: bool) -> list[Result]:
    out: list[Result] = []
    names = ["SEPOLIA_RPC_URL", "ETHERSCAN_API_KEY", *[f"{r}_PRIVATE_KEY" for r in ROLES]]
    for n in names:
        v = env.get(n)
        if n.endswith("_PRIVATE_KEY"):
            ok = bool(v) and re.fullmatch(r"0x[0-9a-fA-F]{64}", v or "") is not None
            out.append((f"환경변수 {n}", ok, "설정됨" if ok else "누락 또는 형식 오류(0x+64 hex)"))
        elif n == "SEPOLIA_RPC_URL":
            ok = not is_placeholder(v) and (v or "").startswith(("http://", "https://"))
            out.append((f"환경변수 {n}", ok, "설정됨" if ok else "플레이스홀더/누락"))
        else:
            ok = not is_placeholder(v)
            out.append((f"환경변수 {n}", ok, "설정됨" if ok else "플레이스홀더/누락"))
    keys = [env.get(f"{r}_PRIVATE_KEY") for r in ROLES]
    out.append(("역할 키가 서로 다름", len({k for k in keys if k}) == len([k for k in keys if k]), "중복 키 없음" if len(set(keys)) == len(keys) else "같은 키를 여러 역할에 재사용"))
    for n, minlen in (("ADMIN_API_TOKEN", 24), ("OWNER_HMAC_SECRET", 24)):
        v = env.get(n, "")
        ok = len(v) >= minlen and not is_placeholder(v)
        out.append((f"{n} 강도(공개 배포용)", ok, f"{minlen}자 이상·기본값 아님" if ok else f"약함 — deploy/make_prod_env.py 로 .env.production 생성 후 사용"))
    for n in ("SIGN_WINDOW_SECONDS", "REFUND_GRACE_SECONDS", "SUBROGATION_GRACE_SECONDS", "HEARTBEAT_TTL_SECONDS"):
        v = env.get(n, "")
        out.append((f"타이밍 {n}", v.isdigit() and int(v) > 0, f"{v}초" if v.isdigit() else "누락"))
    sg = env.get("SUBROGATION_GRACE_SECONDS", "")
    if sg.isdigit():
        out.append(("시나리오 C 라이브 시연 가능(대위변제 유예 ≤ 900초)", int(sg) <= 900, f"{sg}초" + ("" if int(sg) <= 900 else " — 길면 테스트넷에서 C를 라이브로 못 돌린다")))
    return out


def check_git() -> list[Result]:
    out: list[Result] = []
    files = run(["git", "ls-files"]).stdout.split()
    probs = scan_tracked_secrets(files)
    out.append(("저장소에 키·비밀 파일 없음", not probs, "추적 파일에서 발견 없음" if not probs else "; ".join(probs[:3])))
    ignored = run(["git", "check-ignore", ".env"], check=False).returncode == 0
    out.append((".env 가 .gitignore 대상", ignored, "무시됨" if ignored else ".gitignore 에 .env 추가 필요"))
    dirty = run(["git", "status", "--porcelain"]).stdout.strip()
    out.append(("커밋되지 않은 변경 없음", not dirty, "깨끗함" if not dirty else f"{len(dirty.splitlines())}개 파일 변경됨"))
    return out


def check_slither() -> list[Result]:
    rep = ROOT / "reports" / "slither.json"
    if not rep.exists():
        return [("slither 결과", False, "reports/slither.json 없음 — slither 를 먼저 실행")]
    d = json.loads(rep.read_text(encoding="utf-8"))
    found = len(d.get("results", {}).get("detectors", []))
    newest_src = max(p.stat().st_mtime for p in (ROOT / "contracts" / "src").glob("*.sol"))
    stale = newest_src > rep.stat().st_mtime
    return [("slither 탐지 0건", found == 0 and d.get("success", False), f"{found}건"), ("slither 결과가 최신 소스 기준", not stale, "최신" if not stale else "소스가 보고서보다 새로움 — 재실행 필요")]


def check_tests() -> list[Result]:
    out: list[Result] = []
    f = run([foundry("forge"), "test", "-q"], cwd=ROOT / "contracts", check=False)
    out.append(("forge test", f.returncode == 0, "통과" if f.returncode == 0 else (f.stdout + f.stderr)[-200:]))
    py = ROOT / ".venv" / ("Scripts" if sys.platform == "win32" else "bin") / "python"
    p = run([str(py if py.exists() else sys.executable), "-m", "pytest", "backend/tests", "-q", "-p", "no:cacheprovider"], check=False)
    out.append(("backend pytest", p.returncode == 0, "통과" if p.returncode == 0 else p.stdout[-200:]))
    v = run(["npx", "vitest", "run"], cwd=ROOT / "frontend", check=False) if sys.platform != "win32" else run(["cmd", "/c", "npx", "vitest", "run"], cwd=ROOT / "frontend", check=False)
    out.append(("frontend vitest", v.returncode == 0, "통과" if v.returncode == 0 else (v.stdout + v.stderr)[-200:]))
    return out


def check_network(env: dict[str, str]) -> list[Result]:
    out: list[Result] = []
    if is_placeholder(env.get("SEPOLIA_RPC_URL")):
        return [("RPC 연결", False, "SEPOLIA_RPC_URL 미설정")]
    w3 = web3_for(env["SEPOLIA_RPC_URL"])
    cid = w3.eth.chain_id
    out.append(("RPC 체인이 Sepolia(11155111)", cid == SEPOLIA_CHAIN_ID, f"chainId={cid}" + (" — 메인넷이면 즉시 중단" if cid == 1 else "")))
    if cid != SEPOLIA_CHAIN_ID:
        return out
    gp = w3.eth.gas_price
    out.append(("가스 가격 조회", True, f"{gp / 1e9:.3f} gwei"))
    for role, addr in role_addresses(env).items():
        bal = w3.eth.get_balance(addr) / 1e18
        need = MIN_BALANCE_ETH.get(role, DEFAULT_MIN_ETH)
        out.append((f"잔액 {role}", bal >= need, f"{bal:.4f} ETH (필요 ≥ {need})"))
    return out


def render(title: str, rows: list[Result]) -> bool:
    print(f"\n### {title}")
    for name, ok, note in rows:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name} — {note}")
    return all(ok for _, ok, _ in rows)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="네트워크(RPC·잔액) 점검 생략")
    ap.add_argument("--run-tests", action="store_true", help="forge/pytest/vitest 를 실제로 실행(수 분 소요)")
    ap.add_argument("--env-file", default=None)
    a = ap.parse_args()
    env = load_env(Path(a.env_file) if a.env_file else None)
    ok = render("저장소", check_git())
    ok &= render("환경변수 (값은 출력하지 않음)", check_env(env, a.offline))
    ok &= render("정적 분석", check_slither())
    if a.run_tests:
        ok &= render("테스트", check_tests())
    else:
        print("\n### 테스트\n  [SKIP] --run-tests 로 실행하세요 (forge, pytest, vitest)")
    if a.offline:
        print("\n### 네트워크\n  [SKIP] --offline")
    else:
        ok &= render("네트워크 (Sepolia)", check_network(env))
    print("\n결과:", "모든 항목 통과 — 배포 가능" if ok else "미통과 항목이 있습니다 — 배포하지 마세요")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
