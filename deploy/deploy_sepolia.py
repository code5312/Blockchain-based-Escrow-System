"""컨트랙트를 Sepolia 에 배포하고 Etherscan 소스 검증까지 수행한다. 메인넷 배포는 만들지 않는다.

흐름: preflight(네트워크 포함) 통과 확인 → forge script --broadcast --verify → deployments/sepolia.json 검증(체인에 코드가 있는지).
- RPC URL·API 키는 인자가 아닌 환경변수로만 forge 에 전달한다(프로세스 목록에 노출되지 않게).
- --yes 가 없으면 점검만 하고 아무것도 전송하지 않는다.
- --rehearsal <rpc>: 로컬 anvil 로 같은 파이프라인을 리허설한다(검증·Sepolia 확인 생략, 결과는 deployments/rehearsal.json).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import preflight
from _common import ROOT, SEPOLIA_CHAIN_ID, foundry, is_placeholder, load_env, refuse_mainnet, run, web3_for

ADDR_KEYS = ["KRWDepositToken", "PropertyRegistry", "EscrowFactory"]


def validate_deployment(path: Path, w3, expect_chain: int) -> dict:
    """배포 결과 파일이 올바른지, 주소에 실제 코드가 있는지 확인한다."""
    d = json.loads(path.read_text(encoding="utf-8"))
    if int(d["chainId"]) != expect_chain:
        raise SystemExit(f"배포 파일의 chainId({d['chainId']}) 가 기대({expect_chain})와 다릅니다")
    for k in ADDR_KEYS:
        if len(w3.eth.get_code(d[k])) == 0:
            raise SystemExit(f"{k} 주소({d[k]})에 컨트랙트 코드가 없습니다")
    return d


def discard_if_not_deployed(path: Path, w3) -> bool:
    """결과 파일의 주소 중 코드가 없는 것이 있으면 파일을 지우고 True."""
    d = json.loads(path.read_text(encoding="utf-8"))
    if all(len(w3.eth.get_code(d[k])) > 0 for k in ADDR_KEYS):
        return False
    path.unlink()
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--yes", action="store_true", help="실제로 배포(트랜잭션 전송)")
    ap.add_argument("--rehearsal", metavar="RPC", help="로컬 RPC 로 리허설(예: http://127.0.0.1:8545)")
    ap.add_argument("--no-verify", action="store_true", help="Etherscan 검증 생략")
    ap.add_argument("--env-file", default=None, help="기본 .env (공개 배포는 .env.production)")
    a = ap.parse_args()
    env = load_env(Path(a.env_file) if a.env_file else None)

    if a.rehearsal:
        rpc, name, verify = a.rehearsal, "rehearsal", False
        w3 = web3_for(rpc)
        refuse_mainnet(w3.eth.chain_id)
        if w3.eth.chain_id == SEPOLIA_CHAIN_ID:
            sys.exit("리허설 모드는 로컬 체인 전용입니다")
        expect = w3.eth.chain_id
    else:
        rpc, name, verify, expect = env.get("SEPOLIA_RPC_URL", ""), "sepolia", not a.no_verify, SEPOLIA_CHAIN_ID
        rows = preflight.check_env(env, offline=False) + preflight.check_git() + preflight.check_slither() + preflight.check_network(env)
        if not preflight.render("배포 전 점검", rows):
            print("\n점검을 통과하지 못해 배포하지 않습니다.")
            return 1
        w3 = web3_for(rpc)
        if w3.eth.chain_id != SEPOLIA_CHAIN_ID:
            sys.exit("Sepolia 가 아닙니다")
        if verify and is_placeholder(env.get("ETHERSCAN_API_KEY")):
            sys.exit("ETHERSCAN_API_KEY 가 필요합니다(--no-verify 로 건너뛸 수 있음)")

    if not a.yes and not a.rehearsal:
        print("\n점검만 수행했습니다. 실제 배포는 --yes 를 붙여 다시 실행하세요.")
        return 0

    fenv = {k: v for k, v in env.items() if k.endswith("_PRIVATE_KEY") or k.endswith("_SECONDS")}
    # RPC URL 에는 API 키가 들어 있을 수 있어 인자(프로세스 목록에 보임)로 넘기지 않는다.
    # foundry.toml 의 [rpc_endpoints] 별칭(sepolia/local)을 쓰고 실제 URL 은 환경변수로만 전달한다.
    alias = "local" if a.rehearsal else "sepolia"
    fenv.update({"DEPLOYMENT_NAME": name, "SEPOLIA_RPC_URL": rpc if not a.rehearsal else "", "LOCAL_RPC_URL": rpc if a.rehearsal else "",
                 "ETHERSCAN_API_KEY": env.get("ETHERSCAN_API_KEY", "")})
    # --skip-simulation: 가스를 forge 로컬 계산이 아니라 RPC(eth_estimateGas)로 추정한다. Sepolia 의 현재 상태 생성 가스는 로컬 EVM 보다 훨씬 크다.
    cmd = [foundry("forge"), "script", "script/Deploy.s.sol", "--rpc-url", alias, "--broadcast", "--slow", "--skip-simulation"]
    if verify:
        cmd += ["--verify", "--chain", "sepolia", "--retries", "10", "--delay", "15"]
    print("\nforge script 실행 중… (RPC·키는 환경변수로 전달, 인자에 노출하지 않음)")
    res = run(cmd, env=fenv, cwd=ROOT / "contracts", check=False)
    from app.rpc import redact

    tail = redact("\n".join(res.stdout.splitlines()[-25:]))
    print(tail)
    path = ROOT / "deployments" / f"{name}.json"
    if res.returncode != 0:
        print(redact(res.stderr)[-1500:], file=sys.stderr)
        # forge 는 전송 전에 결과 파일을 먼저 쓴다. 체인에 코드가 없으면 가짜 주소이므로 지운다.
        if path.exists() and discard_if_not_deployed(path, w3):
            print(f"{path.name} 의 주소에 코드가 없어 파일을 삭제했습니다.", file=sys.stderr)
        return res.returncode

    if "simulate on-chain transactions pass a RPC URL" in res.stdout:  # 체인에 전송되지 않고 시뮬레이션만 된 경우
        path.unlink(missing_ok=True)
        sys.exit("forge 가 RPC 없이 시뮬레이션만 실행했습니다. 배포가 이루어지지 않았습니다(결과 파일 삭제).")
    d = validate_deployment(path, w3, expect)
    print(f"\n배포 완료 · {path.relative_to(ROOT)}")
    for k in ADDR_KEYS:
        link = f"https://sepolia.etherscan.io/address/{d[k]}#code" if name == "sepolia" else ""
        print(f"  {k}: {d[k]} {link}")
    if name == "sepolia":
        print("\n다음: git add deployments/sepolia.json && git commit  (공개 주소만 들어 있음)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
