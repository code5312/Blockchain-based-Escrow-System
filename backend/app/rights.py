"""rightsHash 계산 (설계서 7.2).

rightsHash = keccak256(abi.encode(registryNo, ownerIdHash, lastReceiptNo, encumbrances[]))

정확한 인코딩 규격(임차인이 같은 값을 재현할 수 있도록 고정):
  - registryNo      : string  (예: "1101-2026-000001")
  - ownerIdHash     : bytes32 (등기소가 HMAC-SHA256 으로 만든 값. 설계서 10장)
  - lastReceiptNo   : uint64  (등기부의 마지막 접수번호. 어떤 신규 접수든 값이 바뀐다)
  - encumbrances    : (uint8 kind, uint256 maxAmount, uint64 receiptNo)[]  접수번호 오름차순,
                      말소되지 않은 항목만
  kind: MORTGAGE=1(근저당) SEIZURE=2(가압류) INJUNCTION=3(가처분) LEASE_REGISTRATION=4(임차권등기)

propertyId = keccak256(bytes(registryNo))
seniorDebt = MORTGAGE 항목의 maxAmount 합계(원)
조회 시각은 해시에 넣지 않는다(변동이 없는데 값이 바뀌지 않게).
"""
from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass

from eth_abi import encode
from eth_utils import keccak

KIND_CODES = {"MORTGAGE": 1, "SEIZURE": 2, "INJUNCTION": 3, "LEASE_REGISTRATION": 4}
CODE_KINDS = {v: k for k, v in KIND_CODES.items()}
ENC_ABI = "(uint8,uint256,uint64)[]"


@dataclass(frozen=True)
class Enc:
    kind: str
    max_amount: int
    receipt_no: int

    def tuple(self) -> tuple[int, int, int]:
        if self.kind not in KIND_CODES:
            raise ValueError(f"알 수 없는 권리 종류: {self.kind}")
        return (KIND_CODES[self.kind], int(self.max_amount), int(self.receipt_no))


def owner_id_hash(secret: str, owner_id: str) -> bytes:
    """소유자 식별자의 HMAC-SHA256. 경우의 수가 작은 값은 단순 해시로는 전수 대입으로 복원되므로 키 있는 HMAC 을 쓴다."""
    return hmac.new(secret.encode("utf-8"), owner_id.encode("utf-8"), hashlib.sha256).digest()


def property_id(registry_no: str) -> bytes:
    return keccak(text=registry_no)


def compute_rights_hash(registry_no: str, owner_hash: bytes, last_receipt_no: int, encumbrances: list[Enc]) -> bytes:
    if len(owner_hash) != 32:
        raise ValueError("ownerIdHash 는 32바이트여야 합니다")
    encs = sorted(encumbrances, key=lambda e: e.receipt_no)
    return keccak(
        encode(
            ["string", "bytes32", "uint64", ENC_ABI],
            [registry_no, owner_hash, int(last_receipt_no), [e.tuple() for e in encs]],
        )
    )


def senior_debt(encumbrances: list[Enc]) -> int:
    return sum(int(e.max_amount) for e in encumbrances if e.kind == "MORTGAGE")


def hx(b: bytes) -> str:
    return "0x" + b.hex()
