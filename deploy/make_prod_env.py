"""공개 배포용 .env.production 을 만든다. 값은 화면에 출력하지 않는다.

- .env 의 RPC·역할 키를 복사하고, 약한 기본값 대신 강한 ADMIN_API_TOKEN / OWNER_HMAC_SECRET 을 새로 생성한다.
- Sepolia 시연용 타이밍(deploy/sepolia.env.example)과 운영 설정(CONFIRMATIONS=2 등)을 넣는다.
- 이미 있으면 덮어쓰지 않는다(--force).
"""
from __future__ import annotations

import argparse
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import ROLES, ROOT, is_placeholder, load_env


def build(base: dict[str, str], timing: dict[str, str], cors: str) -> str:
    lines = [
        "# 공개 배포용 (Sepolia 데모). 절대 커밋하지 않는다. 플랫폼 시크릿 저장소에 import 한다.",
        "CHAIN_ID=11155111",
        f"SEPOLIA_RPC_URL={base.get('SEPOLIA_RPC_URL', '')}",
        f"RPC_URL={base.get('SEPOLIA_RPC_URL', '')}",
        f"ETHERSCAN_API_KEY={base.get('ETHERSCAN_API_KEY', '')}",
        "DEPLOYMENT_NAME=sepolia",
        "DATABASE_URL=sqlite:////data/safejeonse.db",
        *[f"{r}_PRIVATE_KEY={base.get(f'{r}_PRIVATE_KEY', '')}" for r in ROLES],
        f"ADMIN_API_TOKEN={secrets.token_urlsafe(32)}",
        f"OWNER_HMAC_SECRET={secrets.token_urlsafe(32)}",
        *[f"{k}={v}" for k, v in timing.items()],
        "CONFIRMATIONS=2",
        "LOG_BLOCK_RANGE=500",
        "ADAPTER_ENABLED=true",
        "INDEXER_ENABLED=true",
        "HEARTBEAT_INTERVAL_SECONDS=300",
        "ORACLE_SUBMIT_MODE=sig",
        "OPPOSABILITY_MODE=demo",
        "DEMO_OPPOSABILITY_DELAY_SECONDS=20",
        f"CORS_ORIGINS={cors}",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cors", default="https://<your-app>.vercel.app", help="프론트엔드 도메인(쉼표로 여러 개)")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    out = ROOT / ".env.production"
    if out.exists() and not a.force:
        print(f"{out.name} 이 이미 있습니다. 덮어쓰려면 --force (기존 토큰이 바뀝니다)", file=sys.stderr)
        return 1
    base = load_env()
    missing = [k for k in ("SEPOLIA_RPC_URL", "ETHERSCAN_API_KEY", *[f"{r}_PRIVATE_KEY" for r in ROLES]) if is_placeholder(base.get(k))]
    if missing:
        print("다음 값이 .env 에 없거나 플레이스홀더입니다:", ", ".join(missing), file=sys.stderr)
        return 1
    timing = load_env(ROOT / "deploy" / "sepolia.env.example")
    out.write_text(build(base, timing, a.cors), encoding="utf-8")
    print(f"{out.name} 생성 완료 (값은 출력하지 않음). 커밋되지 않는다(.gitignore).")
    print("다음: fly secrets import < .env.production  (또는 플랫폼 대시보드에 붙여넣기)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
