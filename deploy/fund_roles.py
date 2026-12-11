"""DEPLOYER 지갑의 Sepolia ETH 를 다른 역할 지갑에 나눠 준다(가스용). 기본은 드라이런, --yes 가 있어야 전송한다.

파우셋은 지갑당 한도가 있어 deployer 한 곳에 받고 여기서 분배하는 편이 낫다.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import DEFAULT_MIN_ETH, MIN_BALANCE_ETH, ROLES, SEPOLIA_CHAIN_ID, is_placeholder, load_env, refuse_mainnet, role_addresses, web3_for


def plan(balances: dict[str, float], target: float, deployer_reserve: float) -> dict[str, float]:
    """각 역할을 target 까지 채우는 데 필요한 금액. deployer 는 배포 가스(reserve)를 남겨야 한다."""
    need = {r: round(target - b, 6) for r, b in balances.items() if r != "DEPLOYER" and b < target}
    total = sum(need.values())
    avail = balances.get("DEPLOYER", 0.0) - deployer_reserve
    if total > avail:
        raise ValueError(f"deployer 잔액 부족: 분배에 {total:.4f} ETH 필요, 여유분은 {avail:.4f} ETH (배포용 {deployer_reserve} ETH 보존)")
    return need


def send_eth(w3, acct, to: str, value: int, nonce: int) -> str:
    """ETH 를 보내고 영수증이 성공인지 확인한다.

    가스는 21000 으로 고정하지 않고 RPC 에 묻는다. 2026-12 Sepolia 는 처음 쓰는 주소로의 송금에 약 207,000 가스가 든다.
    """
    gas = w3.eth.estimate_gas({"from": acct.address, "to": to, "value": value})
    tip = w3.eth.max_priority_fee
    tx = {"to": to, "value": value, "gas": gas * 12 // 10, "nonce": nonce, "chainId": w3.eth.chain_id,
          "maxFeePerGas": w3.eth.get_block("latest")["baseFeePerGas"] * 2 + tip, "maxPriorityFeePerGas": tip}
    h = w3.eth.send_raw_transaction(acct.sign_transaction(tx).raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(h, timeout=180)
    if receipt["status"] != 1:
        raise SystemExit(f"송금 실패(status 0): {h.hex()}")
    return h.hex()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", type=float, default=DEFAULT_MIN_ETH, help="역할당 목표 잔액(ETH)")
    ap.add_argument("--yes", action="store_true", help="실제로 전송")
    a = ap.parse_args()
    env = load_env()
    if is_placeholder(env.get("SEPOLIA_RPC_URL")):
        print("SEPOLIA_RPC_URL 이 설정되지 않았습니다", file=sys.stderr)
        return 1
    w3 = web3_for(env["SEPOLIA_RPC_URL"])
    refuse_mainnet(w3.eth.chain_id)
    if w3.eth.chain_id != SEPOLIA_CHAIN_ID:
        print(f"Sepolia 가 아닙니다 (chainId={w3.eth.chain_id})", file=sys.stderr)
        return 1
    addrs = role_addresses(env)
    bal = {r: w3.eth.get_balance(a_) / 1e18 for r, a_ in addrs.items()}
    try:
        need = plan(bal, a.target, MIN_BALANCE_ETH["DEPLOYER"])
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    print("역할별 현재 잔액(ETH):", {r: round(b, 4) for r, b in bal.items()})
    if not need:
        print("모든 역할이 목표 잔액 이상입니다. 전송할 것이 없습니다.")
        return 0
    for r, v in need.items():
        print(f"  DEPLOYER -> {r} ({addrs[r]}): {v} ETH")
    if not a.yes:
        print("\n드라이런입니다. 실제로 보내려면 --yes 를 붙이세요.")
        return 0
    from eth_account import Account

    acct = Account.from_key(env["DEPLOYER_PRIVATE_KEY"])
    nonce = w3.eth.get_transaction_count(acct.address, "pending")
    for r, v in need.items():
        h = send_eth(w3, acct, addrs[r], w3.to_wei(v, "ether"), nonce)
        print(f"  전송 완료 {r}: {h}")
        nonce += 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
