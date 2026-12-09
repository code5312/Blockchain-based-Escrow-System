// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {KRWDepositToken} from "../src/KRWDepositToken.sol";
import {PropertyRegistry} from "../src/PropertyRegistry.sol";
import {EscrowFactory} from "../src/EscrowFactory.sol";
import {JeonseEscrow, EscrowTiming} from "../src/JeonseEscrow.sol";

/// @dev 모든 테스트의 공통 환경. 설계서 11.1 설정(보증금 2억 원, 계약금 10%)을 따른다.
abstract contract Base is Test {
    // 오라클은 EIP-712 서명 테스트를 위해 개인키를 가진다.
    uint256 internal constant REGISTRY_PK = 0xA11CE;
    uint256 internal constant TAX_PK = 0xB0B;

    address internal bank = makeAddr("bank");
    address internal hug = makeAddr("hug");
    address internal civil = makeAddr("civil");
    address internal admin = makeAddr("admin");
    address internal broker = makeAddr("broker");
    address internal landlord = makeAddr("landlord");
    address internal tenant = makeAddr("tenant");
    address internal stranger = makeAddr("stranger");
    address internal registryOracle;
    address internal taxOracle;

    KRWDepositToken internal krw;
    PropertyRegistry internal registry;
    EscrowFactory internal factory;
    JeonseEscrow internal escrow;

    bytes32 internal constant PID = keccak256("registryNo:1101-2026-000001");
    bytes32 internal constant H0 = keccak256("rights-v0");
    bytes32 internal constant H1 = keccak256("rights-v1-mortgage");
    bytes32 internal constant DOC = keccak256("contract.pdf");
    uint256 internal constant DEPOSIT = 200_000_000;
    uint256 internal constant DOWN = 20_000_000; // 계약금 10%
    uint64 internal constant TTL = 10 minutes;

    uint64 internal B; // 잔금일
    uint64 internal E; // 만기일

    function setUp() public virtual {
        vm.warp(1_800_000_000);
        registryOracle = vm.addr(REGISTRY_PK);
        taxOracle = vm.addr(TAX_PK);

        krw = new KRWDepositToken(bank);
        registry = new PropertyRegistry(registryOracle, taxOracle, hug, TTL);
        factory = new EscrowFactory(registry, krw, hug, civil, admin, EscrowTiming(7 days, 7 days, 30 days));
        vm.prank(admin);
        factory.setBroker(broker, true);

        vm.startPrank(bank);
        krw.mint(tenant, 1_000_000_000);
        krw.mint(landlord, 1_000_000_000);
        krw.mint(hug, 1_000_000_000);
        vm.stopPrank();

        // 사전 조건: 매물 등록, 체납 없음, 보증 가능, 생존 신호
        vm.prank(registryOracle);
        registry.registerProperty(PID, H0, 0, 100);
        vm.prank(hug);
        registry.setEligibility(PID, true);
        _beat();

        B = uint64(block.timestamp + 10 days);
        E = B + 730 days;
        escrow = _create(landlord, tenant);
    }

    function _create(address l, address t) internal returns (JeonseEscrow e) {
        vm.prank(broker);
        e = JeonseEscrow(factory.createEscrow(PID, l, t, DEPOSIT, B, E, DOC));
    }

    function _beat() internal {
        vm.prank(registryOracle);
        registry.heartbeat();
        vm.prank(taxOracle);
        registry.heartbeat();
    }

    function _signBoth() internal {
        vm.prank(landlord);
        escrow.sign();
        vm.prank(tenant);
        escrow.sign();
    }

    function _fund(uint256 v) internal {
        vm.startPrank(tenant);
        krw.approve(address(escrow), type(uint256).max);
        escrow.depositFunds(v);
        vm.stopPrank();
    }

    /// 서명 완료 + 계약금·잔금 전액 예치 → Funded
    function _toFunded() internal {
        _signBoth();
        _fund(DOWN);
        vm.warp(B);
        _fund(DEPOSIT - DOWN);
    }

    function _approveGuarantee() internal {
        vm.prank(hug);
        escrow.approveGuarantee(keccak256("cert"));
    }

    /// Funded + 보증 승인 + 대항력(B+1일) 기록 + 시간 경과 → release 직전
    function _toReleasable() internal {
        _toFunded();
        _approveGuarantee();
        vm.prank(civil);
        escrow.confirmOpposability(B + 1 days);
        vm.warp(B + 1 days);
        _beat();
    }

    function _toActive() internal {
        _toReleasable();
        escrow.release();
    }

    function _rightsChange(uint64 receiptNo) internal {
        vm.prank(registryOracle);
        registry.updateRights(PID, H1, 150_000_000, receiptNo);
    }

    function _state() internal view returns (JeonseEscrow.State) {
        return escrow.state();
    }

    function _bal(address a) internal view returns (uint256) {
        return krw.balanceOf(a);
    }
}
