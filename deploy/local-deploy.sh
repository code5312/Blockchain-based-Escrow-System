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
ETH_RPC_URL="$RPC" DEPLOYMENT_NAME=local forge script script/Deploy.s.sol --broadcast --slow
echo "deployed: /work/deployments/local.json"
