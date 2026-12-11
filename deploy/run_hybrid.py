"""하이브리드 데모: 이 PC 에서 백엔드를 Sepolia 에 연결해 실행한다. 공개는 별도의 터널(cloudflared)이 맡는다.

- .env.production 을 읽고(값은 출력하지 않는다), DB 는 로컬 파일(data/sepolia.db)을 쓴다.
- 127.0.0.1 에서만 받는다.
- 켜져 있는 동안 5분마다 Heartbeat 트랜잭션을 보낸다(테스트 ETH 사용). 끄려면 Ctrl+C.

사용: python deploy/run_hybrid.py [--cors https://<app>.vercel.app]
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import ROOT, SEPOLIA_CHAIN_ID, load_env, refuse_mainnet, web3_for


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cors", default="", help="추가로 허용할 프론트엔드 도메인(쉼표로 여러 개)")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    env = load_env(ROOT / ".env.production")
    if not env:
        sys.exit(".env.production 이 없습니다. 먼저 python deploy/make_prod_env.py")
    chain_id = web3_for(env["RPC_URL"]).eth.chain_id
    refuse_mainnet(chain_id)
    if chain_id != SEPOLIA_CHAIN_ID:
        sys.exit(f"Sepolia 가 아닙니다 (chainId={chain_id})")
    data = ROOT / "data"
    data.mkdir(exist_ok=True)
    origins = ["http://localhost:5173", *[o for o in a.cors.split(",") if o]]
    env.update({"DATABASE_URL": f"sqlite:///{(data / 'sepolia.db').as_posix()}", "CORS_ORIGINS": ",".join(origins)})
    print(f"백엔드 시작: http://127.0.0.1:{a.port} (Sepolia)")
    cmd = [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(a.port), "--workers", "1"]
    return subprocess.run(cmd, cwd=ROOT / "backend", env={**os.environ, **env}).returncode


if __name__ == "__main__":
    raise SystemExit(main())
