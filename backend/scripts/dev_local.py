"""로컬 개발 환경: anvil 실행 → (없으면) 데모 키 생성 → 계정 충전 → 컨트랙트 배포.

사용: python backend/scripts/dev_local.py   (종료: Ctrl+C, anvil 도 함께 종료)
이후 다른 터미널에서: cd backend && uvicorn app.main:app --port 8000
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from eth_account import Account
from web3 import Web3

ROOT = Path(__file__).resolve().parents[2]
ROLES = ["DEPLOYER", "ADMIN", "BANK", "HUG", "REGISTRY_ORACLE", "TAX_ORACLE", "CIVIL_ORACLE", "BROKER", "LANDLORD", "TENANT"]


def find(name: str) -> str:
    p = shutil.which(name)
    if p:
        return p
    c = Path.home() / ".foundry" / "bin" / (name + (".exe" if os.name == "nt" else ""))
    if c.exists():
        return str(c)
    sys.exit(f"{name} 을 찾을 수 없습니다 (Foundry 설치 필요)")


def load_env() -> dict[str, str]:
    env_path = ROOT / ".env"
    if not env_path.exists():
        subprocess.run([sys.executable, str(ROOT / "backend/scripts/gen_demo_keys.py")], check=True)
    out = {}
    for line in env_path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([A-Z0-9_]+)=(.*)$", line)
        if m:
            out[m.group(1)] = m.group(2).strip()
    return out


def main() -> int:
    env = load_env()
    port = 8545
    anvil = subprocess.Popen([find("anvil"), "--port", str(port), "--silent"])
    rpc = f"http://127.0.0.1:{port}"
    w3 = Web3(Web3.HTTPProvider(rpc))
    for _ in range(100):
        try:
            if w3.is_connected():
                break
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.1)
    try:
        for r in ROLES:
            addr = Account.from_key(env[f"{r}_PRIVATE_KEY"]).address
            w3.provider.make_request("anvil_setBalance", [addr, hex(10_000 * 10**18)])
        run_env = {**os.environ, **env, "RPC_URL": rpc, "DEPLOYMENT_NAME": "local"}
        subprocess.run([find("forge"), "script", "script/Deploy.s.sol", "--rpc-url", rpc, "--broadcast", "--slow"],
                       cwd=ROOT / "contracts", env=run_env, check=True)
        print(f"\n로컬 체인 준비 완료: {rpc}  (deployments/local.json)")
        print("RPC_URL=http://127.0.0.1:8545, DEPLOYMENT_NAME=local 로 백엔드를 실행하세요. Ctrl+C 로 종료.")
        anvil.wait()
    except KeyboardInterrupt:
        pass
    finally:
        anvil.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
