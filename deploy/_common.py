"""배포 도구 공용: .env 읽기(값은 출력하지 않는다), RPC 연결, 안전장치."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):  # Windows 콘솔(cp949)에서도 한글·기호가 깨지거나 예외를 내지 않게
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except Exception:  # noqa: BLE001
        pass

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT / "backend"))  # app.rpc: RPC URL 의 키를 예외에서 지우는 provider
SEPOLIA_CHAIN_ID = 11155111
ROLES = ["DEPLOYER", "ADMIN", "BANK", "HUG", "REGISTRY_ORACLE", "TAX_ORACLE", "CIVIL_ORACLE", "BROKER", "LANDLORD", "TENANT"]
# 시연에 필요한 최소 잔액(ETH). 가스 1 gwei 기준: deployer 0.02 ETH = 2천만 가스(배포 약 7M + 오라클 중계),
# 역할당 0.003 ETH = 3백만 가스. 2026-12 Sepolia 실측 가스 가격은 0.001 gwei 미만이라 여유가 크다.
MIN_BALANCE_ETH = {"DEPLOYER": 0.02}
DEFAULT_MIN_ETH = 0.003
PLACEHOLDER = re.compile(r"<[^>]*>|^$|change-me|your[_-]?key", re.I)


def load_env(path: Path | None = None) -> dict[str, str]:
    """.env 를 읽는다. 값은 호출자가 출력하지 않도록 주의한다."""
    p = path or ROOT / ".env"
    out: dict[str, str] = {}
    if not p.exists():
        return out
    for line in p.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$", line)
        if m and not line.lstrip().startswith("#"):
            out[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return out


def is_placeholder(v: str | None) -> bool:
    return v is None or bool(PLACEHOLDER.search(v))


def run(cmd: list[str], env: dict[str, str] | None = None, cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, env={**os.environ, **(env or {})}, cwd=cwd or ROOT, text=True, capture_output=True, check=check)


def foundry(name: str) -> str:
    import shutil

    p = shutil.which(name)
    if p:
        return p
    c = Path.home() / ".foundry" / "bin" / (name + (".exe" if os.name == "nt" else ""))
    if c.exists():
        return str(c)
    sys.exit(f"{name} 을 찾을 수 없습니다 (Foundry 설치 필요)")


def web3_for(rpc: str):
    from web3 import Web3

    from app.rpc import SafeHTTPProvider

    w3 = Web3(SafeHTTPProvider(rpc, request_kwargs={"timeout": 30}))
    if not w3.is_connected():
        raise SystemExit("RPC 에 연결할 수 없습니다 (SEPOLIA_RPC_URL 을 확인하세요)")
    return w3


def role_addresses(env: dict[str, str]) -> dict[str, str]:
    from eth_account import Account

    return {r: Account.from_key(env[f"{r}_PRIVATE_KEY"]).address for r in ROLES if not is_placeholder(env.get(f"{r}_PRIVATE_KEY"))}


def refuse_mainnet(chain_id: int) -> None:
    if chain_id == 1:
        raise SystemExit("메인넷(chainId 1)에는 어떤 배포·전송도 하지 않습니다. 이 프로젝트는 테스트넷 데모입니다.")
