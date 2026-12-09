"""데모 전용 지갑 키를 새로 만들어 .env 에 기록한다.

- 이 프로젝트 전용 새 키만 만든다. 개인 지갑 키를 넣지 말 것.
- 이미 .env 가 있으면 덮어쓰지 않는다(--force 로만 덮어쓰기).
- 개인키는 화면에 출력하지 않고 주소만 출력한다.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from eth_account import Account

ROOT = Path(__file__).resolve().parents[2]
ROLES = [
    "DEPLOYER", "ADMIN", "BANK", "HUG", "REGISTRY_ORACLE", "TAX_ORACLE",
    "CIVIL_ORACLE", "BROKER", "LANDLORD", "TENANT",
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    env_path = ROOT / ".env"
    if env_path.exists() and not args.force:
        print(".env 가 이미 있습니다. 덮어쓰려면 --force", file=sys.stderr)
        return 1
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    print("역할별 주소 (Sepolia 가스용 ETH는 이 주소들로 받는다):")
    for role in ROLES:
        acct = Account.create()
        key = "0x" + acct.key.hex().removeprefix("0x")
        text, n = re.subn(rf"^{role}_PRIVATE_KEY=.*$", f"{role}_PRIVATE_KEY={key}", text, flags=re.M)
        assert n == 1, role
        print(f"  {role:<16} {acct.address}")
    env_path.write_text(text, encoding="utf-8")
    print(f"\n{env_path} 에 기록했습니다. 이 파일은 커밋되지 않습니다(.gitignore).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
