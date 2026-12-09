// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script, console2} from "forge-std/Script.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {KRWDepositToken} from "../src/KRWDepositToken.sol";
import {PropertyRegistry} from "../src/PropertyRegistry.sol";
import {EscrowFactory} from "../src/EscrowFactory.sol";
import {EscrowTiming} from "../src/JeonseEscrow.sol";

/// @notice 데모 배포 스크립트(로컬 anvil / Sepolia 공용). 메인넷 배포용이 아니다.
/// 모든 역할 주소는 *_PRIVATE_KEY 환경변수에서 파생한다. 결과는 deployments/<DEPLOYMENT_NAME>.json 에 기록한다.
contract Deploy is Script {
    struct Roles {
        address bank;
        address hug;
        address registryOracle;
        address taxOracle;
        address civilOracle;
        address admin;
        address broker;
    }

    function run() external {
        require(block.chainid != 1, "mainnet deployment is not supported");

        uint256 deployerPk = vm.envUint("DEPLOYER_PRIVATE_KEY");
        uint256 adminPk = vm.envUint("ADMIN_PRIVATE_KEY");
        Roles memory r = Roles({
            bank: vm.addr(vm.envUint("BANK_PRIVATE_KEY")),
            hug: vm.addr(vm.envUint("HUG_PRIVATE_KEY")),
            registryOracle: vm.addr(vm.envUint("REGISTRY_ORACLE_PRIVATE_KEY")),
            taxOracle: vm.addr(vm.envUint("TAX_ORACLE_PRIVATE_KEY")),
            civilOracle: vm.addr(vm.envUint("CIVIL_ORACLE_PRIVATE_KEY")),
            admin: vm.addr(adminPk),
            broker: vm.addr(vm.envUint("BROKER_PRIVATE_KEY"))
        });
        EscrowTiming memory t = EscrowTiming({
            signWindow: uint64(vm.envOr("SIGN_WINDOW_SECONDS", uint256(7 days))),
            refundGrace: uint64(vm.envOr("REFUND_GRACE_SECONDS", uint256(7 days))),
            subrogationGrace: uint64(vm.envOr("SUBROGATION_GRACE_SECONDS", uint256(30 days)))
        });
        uint64 ttl = uint64(vm.envOr("HEARTBEAT_TTL_SECONDS", uint256(10 minutes)));

        vm.startBroadcast(deployerPk);
        KRWDepositToken token = new KRWDepositToken(r.bank);
        PropertyRegistry registry = new PropertyRegistry(r.registryOracle, r.taxOracle, r.hug, ttl);
        EscrowFactory factory = new EscrowFactory(registry, IERC20(address(token)), r.hug, r.civilOracle, r.admin, t);
        vm.stopBroadcast();
        uint256 deployBlock = block.number;

        // 관리자(컨소시엄 다중서명의 데모 대역)가 중개사를 등록
        vm.startBroadcast(adminPk);
        factory.setBroker(r.broker, true);
        vm.stopBroadcast();

        _write(token, registry, factory, r, t, ttl, deployBlock);
        console2.log("KRWDepositToken", address(token));
        console2.log("PropertyRegistry", address(registry));
        console2.log("EscrowFactory", address(factory));
    }

    function _write(
        KRWDepositToken token,
        PropertyRegistry registry,
        EscrowFactory factory,
        Roles memory r,
        EscrowTiming memory t,
        uint64 ttl,
        uint256 deployBlock
    ) internal {
        string memory name = vm.envOr("DEPLOYMENT_NAME", string("local"));
        string memory k = "deployment";
        vm.serializeUint(k, "chainId", block.chainid);
        vm.serializeUint(k, "deployBlock", deployBlock);
        vm.serializeAddress(k, "KRWDepositToken", address(token));
        vm.serializeAddress(k, "PropertyRegistry", address(registry));
        vm.serializeAddress(k, "EscrowFactory", address(factory));
        vm.serializeUint(k, "signWindow", t.signWindow);
        vm.serializeUint(k, "refundGrace", t.refundGrace);
        vm.serializeUint(k, "subrogationGrace", t.subrogationGrace);
        vm.serializeUint(k, "heartbeatTtl", ttl);

        string memory rk = "roles";
        vm.serializeAddress(rk, "bank", r.bank);
        vm.serializeAddress(rk, "hug", r.hug);
        vm.serializeAddress(rk, "registryOracle", r.registryOracle);
        vm.serializeAddress(rk, "taxOracle", r.taxOracle);
        vm.serializeAddress(rk, "civilOracle", r.civilOracle);
        vm.serializeAddress(rk, "admin", r.admin);
        string memory rolesJson = vm.serializeAddress(rk, "broker", r.broker);

        string memory out = vm.serializeString(k, "roles", rolesJson);
        vm.writeJson(out, string.concat("../deployments/", name, ".json"));
    }
}
