"""EIP-712 서명 (설계서 8.5). PropertyRegistry 의 타입 정의와 정확히 일치해야 한다."""
from __future__ import annotations

from typing import Any

from eth_account import Account
from eth_account.messages import encode_typed_data

DOMAIN_NAME = "SafeJeonse"
DOMAIN_VERSION = "1"

TYPES: dict[str, list[dict[str, str]]] = {
    "PropertyRegistration": [
        {"name": "propertyId", "type": "bytes32"},
        {"name": "rightsHash", "type": "bytes32"},
        {"name": "seniorDebt", "type": "uint256"},
        {"name": "receiptNo", "type": "uint64"},
    ],
    "RightsUpdate": [
        {"name": "propertyId", "type": "bytes32"},
        {"name": "rightsHash", "type": "bytes32"},
        {"name": "seniorDebt", "type": "uint256"},
        {"name": "receiptNo", "type": "uint64"},
    ],
    "TaxUpdate": [
        {"name": "landlord", "type": "address"},
        {"name": "arrears", "type": "bool"},
        {"name": "nonce", "type": "uint64"},
    ],
}


def typed_data(primary: str, message: dict[str, Any], chain_id: int, verifying_contract: str) -> dict[str, Any]:
    return {
        "types": {
            "EIP712Domain": [
                {"name": "name", "type": "string"},
                {"name": "version", "type": "string"},
                {"name": "chainId", "type": "uint256"},
                {"name": "verifyingContract", "type": "address"},
            ],
            primary: TYPES[primary],
        },
        "primaryType": primary,
        "domain": {
            "name": DOMAIN_NAME,
            "version": DOMAIN_VERSION,
            "chainId": chain_id,
            "verifyingContract": verifying_contract,
        },
        "message": message,
    }


def sign(private_key: str, primary: str, message: dict[str, Any], chain_id: int, verifying_contract: str) -> str:
    signed = Account.sign_typed_data(private_key, full_message=typed_data(primary, message, chain_id, verifying_contract))
    return "0x" + signed.signature.hex().removeprefix("0x")


def recover(primary: str, message: dict[str, Any], chain_id: int, verifying_contract: str, signature: str) -> str:
    full = typed_data(primary, message, chain_id, verifying_contract)
    return Account.recover_message(encode_typed_data(full_message=full), signature=signature)
