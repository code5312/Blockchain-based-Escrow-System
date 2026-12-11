"""web3.py 래퍼: 배포 정보 로드, 역할별 서명 계정, 사전 호출(revert 사유 확인) 후 전송."""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from eth_account import Account
from web3 import Web3
from web3.contract import Contract
from web3.exceptions import ContractLogicError

from .config import ROLE_NAMES, Settings, get_settings
from .rpc import SafeHTTPProvider

ABI_DIR = Path(__file__).parent / "abi"


class RevertError(Exception):
    """컨트랙트가 revert 한 경우(재시도해도 소용없는 영구 실패)."""


def load_abi(name: str) -> list[dict[str, Any]]:
    return json.loads((ABI_DIR / f"{name}.json").read_text(encoding="utf-8"))


class Chain:
    def __init__(self, settings: Settings | None = None):
        self.s = settings or get_settings()
        self.w3 = Web3(SafeHTTPProvider(self.s.rpc_url, request_kwargs={"timeout": 30}))
        path = self.s.deployment_path
        if not path.exists():
            raise RuntimeError(f"배포 파일이 없습니다: {path} (forge script 로 먼저 배포하세요)")
        self.deployment: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        self.chain_id: int = int(self.deployment["chainId"])
        cs = Web3.to_checksum_address
        self.registry: Contract = self.w3.eth.contract(cs(self.deployment["PropertyRegistry"]), abi=load_abi("PropertyRegistry"))
        self.factory: Contract = self.w3.eth.contract(cs(self.deployment["EscrowFactory"]), abi=load_abi("EscrowFactory"))
        self.token: Contract = self.w3.eth.contract(cs(self.deployment["KRWDepositToken"]), abi=load_abi("KRWDepositToken"))
        self._locks: dict[str, threading.Lock] = {}
        self._accounts: dict[str, Any] = {}

    # ---------------------------------------------------------------- 계정
    def account(self, role: str):
        if role not in ROLE_NAMES:
            raise ValueError(f"알 수 없는 역할: {role}")
        if role not in self._accounts:
            self._accounts[role] = Account.from_key(self.s.key_for(role))
            self._locks[role] = threading.Lock()
        return self._accounts[role]

    def address(self, role: str) -> str:
        return self.account(role).address

    def escrow(self, address: str) -> Contract:
        return self.w3.eth.contract(Web3.to_checksum_address(address), abi=load_abi("JeonseEscrow"))

    # ---------------------------------------------------------------- 전송
    def send(self, role: str, fn, *, gas_buffer: float = 1.3) -> dict[str, Any]:
        """사전 호출(eth_call)로 revert 사유를 확인한 뒤 서명·전송하고 영수증을 기다린다."""
        acct = self.account(role)
        try:
            fn.call({"from": acct.address})
        except ContractLogicError as e:
            raise RevertError(str(e)) from e
        with self._locks[role]:
            try:
                gas = int(fn.estimate_gas({"from": acct.address}) * gas_buffer)
            except ContractLogicError as e:
                raise RevertError(str(e)) from e
            latest = self.w3.eth.get_block("latest")
            base = latest.get("baseFeePerGas", 0)
            try:
                tip = self.w3.eth.max_priority_fee
            except Exception:  # noqa: BLE001
                tip = Web3.to_wei(1, "gwei")
            tx = fn.build_transaction(
                {
                    "from": acct.address,
                    "nonce": self.w3.eth.get_transaction_count(acct.address, "pending"),
                    "gas": gas,
                    "maxFeePerGas": base * 2 + tip,
                    "maxPriorityFeePerGas": tip,
                    "chainId": self.chain_id,
                }
            )
            signed = acct.sign_transaction(tx)
            tx_hash = self.w3.eth.send_raw_transaction(signed.raw_transaction)
            receipt = self.w3.eth.wait_for_transaction_receipt(tx_hash, timeout=180, poll_latency=1)
        if receipt["status"] != 1:
            raise RevertError(f"트랜잭션이 revert 되었습니다: {tx_hash.hex()}")
        return {"tx_hash": "0x" + tx_hash.hex().removeprefix("0x"), "receipt": receipt}

    def now(self) -> int:
        """체인의 현재 시각(블록 타임스탬프). 로컬 시간 조작(anvil)과 무관하게 컨트랙트 기준으로 판단한다."""
        return int(self.w3.eth.get_block("latest")["timestamp"])


_chain: Chain | None = None


def get_chain() -> Chain:
    global _chain
    if _chain is None:
        _chain = Chain()
    return _chain


def reset_chain() -> None:
    global _chain
    _chain = None
