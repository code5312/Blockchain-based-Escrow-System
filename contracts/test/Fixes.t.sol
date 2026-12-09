// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Base} from "./Base.t.sol";
import {JeonseEscrow, EscrowTiming} from "../src/JeonseEscrow.sol";
import {EscrowFactory} from "../src/EscrowFactory.sol";
import {PropertyRegistry} from "../src/PropertyRegistry.sol";

/// @dev 설계서 대비 보완 항목: Funded 동결 방지, 체납 환불, 입력 검증, 누락 이벤트, 시간 파라미터화.
contract FixesTest is Base {
    // ---- 보완 1: Funded 상태 영구 동결 방지 ----
    function test_funded_neverApproved_refundsAfterTimeout() public {
        _toFunded(); // 보증도 대항력도 없다
        vm.expectRevert("no refund condition");
        escrow.refund();
        vm.warp(B + 7 days); // 경계: 초과해야 함
        vm.expectRevert("no refund condition");
        escrow.refund();
        vm.warp(B + 7 days + 1);
        uint256 before = _bal(tenant);
        vm.expectEmit(true, false, false, true, address(escrow));
        emit Refunded(tenant, DEPOSIT, JeonseEscrow.RefundReason.ReleaseTimeout);
        escrow.refund();
        assertEq(_bal(tenant), before + DEPOSIT);
        assertEq(uint8(_state()), uint8(JeonseEscrow.State.Cancelled));
    }

    function test_funded_oracleDownForever_isNotLocked() public {
        _toReleasable();
        vm.warp(B + 30 days); // 오라클이 영구 정지, release 불가
        vm.expectRevert("oracle stale");
        escrow.release();
        escrow.refund(); // 그래도 돈은 돌려받는다
        assertEq(_bal(address(escrow)), 0);
    }

    // ---- 보완 2: 체납 환불 사유 ----
    function test_taxArrearsAfterFunding_refundable() public {
        _toFunded();
        vm.prank(taxOracle);
        registry.setTaxArrears(landlord, true);
        uint256 before = _bal(tenant);
        vm.expectEmit(true, false, false, true, address(escrow));
        emit Refunded(tenant, DEPOSIT, JeonseEscrow.RefundReason.TaxArrears);
        escrow.refund();
        assertEq(_bal(tenant), before + DEPOSIT);
    }

    function test_refundReasonPriority_rightsBeforeGuaranteeBeforeTax() public {
        _toFunded();
        vm.prank(hug);
        escrow.rejectGuarantee();
        vm.prank(taxOracle);
        registry.setTaxArrears(landlord, true);
        _rightsChange(101);
        vm.expectEmit(true, false, false, true, address(escrow));
        emit Refunded(tenant, DEPOSIT, JeonseEscrow.RefundReason.RightsChanged);
        escrow.refund();
    }

    // ---- 보완 3: 기관 입력 검증 ----
    function test_guarantee_decisionIsFinalAndMutuallyExclusive() public {
        _signBoth();
        vm.startPrank(hug);
        escrow.approveGuarantee(bytes32(uint256(1)));
        vm.expectRevert("decided");
        escrow.approveGuarantee(bytes32(uint256(2)));
        vm.expectRevert("decided");
        escrow.rejectGuarantee();
        vm.stopPrank();
    }

    function test_guarantee_rejectThenApproveBlocked() public {
        vm.startPrank(hug);
        escrow.rejectGuarantee();
        vm.expectRevert("decided");
        escrow.approveGuarantee(bytes32(uint256(1)));
        vm.stopPrank();
    }

    function test_guarantee_notAllowedAfterRelease() public {
        _toActive();
        vm.startPrank(hug);
        vm.expectRevert("bad state");
        escrow.rejectGuarantee();
        vm.expectRevert("bad state");
        escrow.approveGuarantee(bytes32(uint256(1)));
        vm.stopPrank();
    }

    function test_opposability_zeroTimeRejected_andCorrectableBeforeRelease() public {
        vm.startPrank(civil);
        vm.expectRevert("zero time");
        escrow.confirmOpposability(0);
        escrow.confirmOpposability(B + 5 days);
        escrow.confirmOpposability(B + 1 days); // 지급 전에는 정정 가능
        vm.stopPrank();
        assertEq(escrow.opposableAt(), B + 1 days);
    }

    function test_opposability_notAfterActive() public {
        _toActive();
        vm.prank(civil);
        vm.expectRevert("bad state");
        escrow.confirmOpposability(B);
    }

    // ---- 보완 4: 생성자 검증(Factory 경유) ----
    function test_create_rejectsBadInputs() public {
        vm.warp(block.timestamp + 8 days);
        escrow.expire(); // 이전 계약 종료
        vm.startPrank(broker);
        vm.expectRevert("deposit zero");
        factory.createEscrow(PID, landlord, tenant, 0, B, E, DOC);
        vm.expectRevert("same party");
        factory.createEscrow(PID, landlord, landlord, DEPOSIT, B, E, DOC);
        vm.expectRevert("zero address");
        factory.createEscrow(PID, address(0), tenant, DEPOSIT, B, E, DOC);
        vm.expectRevert("zero address");
        factory.createEscrow(PID, landlord, address(0), DEPOSIT, B, E, DOC);
        vm.expectRevert("bad dates");
        factory.createEscrow(PID, landlord, tenant, DEPOSIT, E, B, DOC);
        vm.expectRevert("bad dates");
        factory.createEscrow(PID, landlord, tenant, DEPOSIT, B, B, DOC);
        vm.stopPrank();
    }

    function test_constructors_rejectZeroAddressesAndTiming() public {
        vm.expectRevert("zero address");
        new PropertyRegistry(address(0), taxOracle, hug, TTL);
        vm.expectRevert("ttl zero");
        new PropertyRegistry(registryOracle, taxOracle, hug, 0);
        vm.expectRevert("bad timing");
        new EscrowFactory(registry, krw, hug, civil, admin, EscrowTiming(0, 1, 1));
        vm.expectRevert("zero address");
        new EscrowFactory(registry, krw, hug, civil, address(0), EscrowTiming(1, 1, 1));
    }

    function test_depositFunds_zeroRejected() public {
        _signBoth();
        vm.prank(tenant);
        vm.expectRevert("zero amount");
        escrow.depositFunds(0);
    }

    // ---- 보완 5: 누락 이벤트 ----
    function test_events_expiredAndGuaranteeRejectedAndEligibility() public {
        vm.expectEmit(false, false, false, true, address(escrow));
        emit GuaranteeRejected();
        vm.prank(hug);
        escrow.rejectGuarantee();

        vm.warp(block.timestamp + 8 days);
        vm.expectEmit(false, false, false, true, address(escrow));
        emit Expired();
        escrow.expire();

        vm.expectEmit(true, false, false, true, address(registry));
        emit EligibilitySet(PID, false);
        vm.prank(hug);
        registry.setEligibility(PID, false);
    }

    // ---- 보완 6: 시간 파라미터화 (Sepolia 시연용 짧은 값) ----
    function test_timing_parametrized() public {
        EscrowFactory f2 = new EscrowFactory(registry, krw, hug, civil, admin, EscrowTiming(60, 120, 300));
        vm.prank(admin);
        f2.setBroker(broker, true);
        bytes32 id2 = keccak256("p2");
        vm.prank(registryOracle);
        registry.registerProperty(id2, H0, 0, 1);
        vm.prank(hug);
        registry.setEligibility(id2, true);
        uint64 b = uint64(block.timestamp + 100);
        vm.prank(broker);
        JeonseEscrow e2 = JeonseEscrow(f2.createEscrow(id2, landlord, tenant, DEPOSIT, b, b + 1000, DOC));
        assertEq(e2.signWindow(), 60);
        assertEq(e2.refundGrace(), 120);
        assertEq(e2.subrogationGrace(), 300);

        vm.warp(block.timestamp + 61);
        e2.expire(); // 60초 서명 기한

        // 대위변제 유예 300초
        vm.warp(block.timestamp + 1);
        bytes32 id3 = keccak256("p3");
        vm.prank(registryOracle);
        registry.registerProperty(id3, H0, 0, 1);
        vm.prank(hug);
        registry.setEligibility(id3, true);
        uint64 b3 = uint64(block.timestamp + 10);
        vm.prank(broker);
        JeonseEscrow e3 = JeonseEscrow(f2.createEscrow(id3, landlord, tenant, 1000, b3, b3 + 100, DOC));
        vm.prank(landlord);
        e3.sign();
        vm.prank(tenant);
        e3.sign();
        vm.startPrank(tenant);
        krw.approve(address(e3), 1000);
        e3.depositFunds(1000);
        vm.stopPrank();
        vm.prank(hug);
        e3.approveGuarantee(bytes32(uint256(1)));
        vm.prank(civil);
        e3.confirmOpposability(uint64(block.timestamp));
        _beat();
        e3.release();
        vm.prank(hug);
        krw.approve(address(e3), 1000);
        vm.warp(b3 + 100 + 301);
        vm.prank(hug);
        e3.subrogate(); // 30일이 아니라 300초 뒤 가능
        assertEq(uint8(e3.state()), uint8(JeonseEscrow.State.Subrogated));
    }

    event Refunded(address indexed tenant, uint256 amount, JeonseEscrow.RefundReason reason);
    event GuaranteeRejected();
    event Expired();
    event EligibilitySet(bytes32 indexed id, bool ok);
}
