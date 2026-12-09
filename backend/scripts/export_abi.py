"""forge 빌드 산출물에서 ABI 만 추출해 backend/app/abi/ 에 저장한다(Docker 이미지에 forge 가 필요 없게)."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "contracts" / "out"
DEST = ROOT / "backend" / "app" / "abi"
NAMES = {
    "PropertyRegistry": "PropertyRegistry.sol",
    "EscrowFactory": "EscrowFactory.sol",
    "JeonseEscrow": "JeonseEscrow.sol",
    "KRWDepositToken": "KRWDepositToken.sol",
}
DEST.mkdir(parents=True, exist_ok=True)
for name, f in NAMES.items():
    art = json.loads((OUT / f / f"{name}.json").read_text(encoding="utf-8"))
    (DEST / f"{name}.json").write_text(json.dumps(art["abi"], indent=1, ensure_ascii=False), encoding="utf-8")
    print("exported", name, len(art["abi"]), "entries")
