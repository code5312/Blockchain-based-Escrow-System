#!/bin/sh
# Docker Compose 의 deploy 서비스: anvil 을 기다려 역할 지갑을 충전하고 컨트랙트를 배포한다(한 번 실행하고 종료).
set -eu
RPC="${RPC_URL:-http://anvil:8545}"
until cast block-number --rpc-url "$RPC" >/dev/null 2>&1; do sleep 1; done
for role in DEPLOYER ADMIN BANK HUG REGISTRY_ORACLE TAX_ORACLE CIVIL_ORACLE BROKER LANDLORD TENANT; do
  eval "key=\${${role}_PRIVATE_KEY}"
  addr=$(cast wallet address --private-key "$key")
  cast rpc anvil_setBalance "$addr" 0x21E19E0C9BAB2400000 --rpc-url "$RPC" >/dev/null
done
cd /work/contracts
# forge script 는 ETH_RPC_URL 환경변수를 무시하고 시뮬레이션만 한다 → --rpc-url 을 명시한다.
DEPLOYMENT_NAME=local forge script script/Deploy.s.sol --rpc-url "$RPC" --broadcast --slow
# 실제로 배포됐는지 확인한다. 코드가 없는 주소로 보낸 트랜잭션은 성공해 버려서 늦게야 드러난다.
for name in KRWDepositToken PropertyRegistry EscrowFactory; do
  addr=$(sed -n "s/.*\"$name\": *\"\(0x[0-9a-fA-F]*\)\".*/\1/p" /work/deployments/local.json)
  if [ -z "$addr" ] || [ "$(cast code "$addr" --rpc-url "$RPC")" = "0x" ]; then
    echo "배포 실패: $name ($addr) 에 컨트랙트 코드가 없습니다" >&2
    exit 1
  fi
done
echo "deployed: /work/deployments/local.json"
