// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Base} from "./Base.t.sol";
import {JeonseEscrow} from "../src/JeonseEscrow.sol";

/// @dev 설계서 11장의 시나리오 A/B/C와 8.1 상태 전이, 8.3 트랜잭션 표를 그대로 옮긴 테스트.
contract ScenariosTest is Base {
    // ---------------------------------------------------------------- 시나리오 A: 정상 거래
    function test_A_happyPath() public {
        uint256 landlordStart = _bal(landlord);
        uint256 tenantStart = _bal(tenant);
        assertEq(uint8(_state()), uint8(JeonseEscrow.State.Created));
        assertEq(escrow.rightsSnapshot(), H0);
        assertEq(factory.activeEscrow(PID), address(escrow));
        assertTrue(factory.isEscrow(address(escrow)));

        _signBoth();
        _fund(DOWN); // 계약금
        assertEq(uint8(_state()), uint8(JeonseEscrow.State.Created));
        vm.warp(B);
        _fund(DEPOSIT - DOWN); // 잔금
        assertEq(uint8(_state()), uint8(JeonseEscrow.State.Funded));
        assertEq(_bal(address(escrow)), DEPOSIT);

        _approveGuarantee();
        vm.prank(civil);
        escrow.confirmOpposability(B + 1 days);

        // 대항력 전에는 지급 불가
        _beat();
        vm.expectRevert("not opposable");
        escrow.release();

        vm.warp(B + 1 days);
        _beat();
        vm.prank(stranger); // 누구나 호출 가능
        escrow.release();
        assertEq(uint8(_state()), uint8(JeonseEscrow.State.Active));
        assertEq(_bal(landlord), landlordStart + DEPOSIT);
        assertEq(_bal(address(escrow)), 0);

        // 만기 반환
        vm.startPrank(landlord);
        krw.approve(address(escrow), DEPOSIT);
        escrow.depositReturn();
        vm.stopPrank();
        assertEq(_bal(address(escrow)), DEPOSIT);
        vm.prank(tenant);
        escrow.confirmMoveOut();

        assertEq(uint8(_state()), uint8(JeonseEscrow.State.Closed));
        assertEq(_bal(tenant), tenantStart); // 보증금 전액 회수
        assertEq(_bal(address(escrow)), 0);
        assertTrue(escrow.isFinished());
    }

    // ---------------------------------------------------------------- 시나리오 B: 잔금일 근저당
    function test_B_mortgageOnBalanceDay_releaseFails_thenRefund() public {
        uint256 tenantStart = _bal(tenant);
        _toFunded();
        _approveGuarantee();
        vm.prank(civil);
        escrow.confirmOpposability(B + 1 days);

        // 잔금일 당일 근저당 → RightsChanged
        vm.expectEmit(true, false, false, true, address(registry));
        emit RightsChanged(PID, H0, H1, 101);
        _rightsChange(101);

        vm.warp(B + 1 days);
        _beat();
        vm.expectRevert("rights changed");
        escrow.release();

        vm.expectEmit(true, false, false, true, address(escrow));
        emit Refunded(tenant, DEPOSIT, JeonseEscrow.RefundReason.RightsChanged);
        escrow.refund();

        assertEq(uint8(_state()), uint8(JeonseEscrow.State.Cancelled));
        assertEq(_bal(tenant), tenantStart);
        assertEq(_bal(landlord), 1_000_000_000); // 임대인은 한 푼도 못 받음
        assertEq(_bal(address(escrow)), 0);
    }

    // ---------------------------------------------------------------- 시나리오 C: 만기 미반환 → 대위변제
    function test_C_subrogation() public {
        _toActive();
        uint256 tenantBefore = _bal(tenant);
        uint256 hugBefore = _bal(hug);
        vm.prank(hug);
        krw.approve(address(escrow), DEPOSIT);

        vm.warp(E + 30 days); // 정확히 만기+30일: 아직 불가(초과해야 함)
        vm.prank(hug);
        vm.expectRevert("not due");
        escrow.subrogate();

        vm.warp(E + 30 days + 1);
        vm.prank(hug);
        escrow.subrogate();

        assertEq(uint8(_state()), uint8(JeonseEscrow.State.Subrogated));
        assertEq(_bal(tenant), tenantBefore + DEPOSIT);
        assertEq(_bal(hug), hugBefore - DEPOSIT);
        assertEq(_bal(address(escrow)), 0);
    }

    function test_C_subrogationBlockedIfReturnDeposited() public {
        _toActive();
        vm.startPrank(landlord);
        krw.approve(address(escrow), DEPOSIT);
        escrow.depositReturn();
        vm.stopPrank();
        vm.prank(hug);
        krw.approve(address(escrow), DEPOSIT);
        vm.warp(E + 31 days);
        vm.prank(hug);
        vm.expectRevert("not due");
        escrow.subrogate();
    }

    // ---------------------------------------------------------------- 8.1 상태 전이
    function test_expire_whenNotSignedInSevenDays() public {
        vm.prank(landlord);
        escrow.sign(); // 한쪽만 서명
        vm.expectRevert("too early");
        escrow.expire();
        vm.warp(block.timestamp + 7 days + 1);
        escrow.expire();
        assertEq(uint8(_state()), uint8(JeonseEscrow.State.Expired));
        assertTrue(escrow.isFinished());
    }

    function test_expire_notPossibleWhenBothSigned() public {
        _signBoth();
        vm.warp(block.timestamp + 8 days);
        vm.expectRevert("signed");
        escrow.expire();
    }

    function test_refund_createdState_notFundedAfterBalanceDatePlus7() public {
        _signBoth();
        _fund(DOWN);
        vm.expectRevert("no refund condition");
        escrow.refund();
        vm.warp(B + 7 days);
        vm.expectRevert("no refund condition"); // 정확히 B+7일은 아직(초과해야 함)
        escrow.refund();
        vm.warp(B + 7 days + 1);
        uint256 before = _bal(tenant);
        escrow.refund();
        assertEq(_bal(tenant), before + DOWN);
        assertEq(uint8(_state()), uint8(JeonseEscrow.State.Cancelled));
    }

    function test_refund_guaranteeRejected_fromFunded() public {
        _toFunded();
        vm.prank(hug);
        escrow.rejectGuarantee();
        uint256 before = _bal(tenant);
        escrow.refund();
        assertEq(_bal(tenant), before + DEPOSIT);
        assertEq(uint8(_state()), uint8(JeonseEscrow.State.Cancelled));
    }

    function test_refund_rightsChanged_fromCreated() public {
        _signBoth();
        _fund(DOWN);
        _rightsChange(101);
        uint256 before = _bal(tenant);
        escrow.refund();
        assertEq(_bal(tenant), before + DOWN);
    }

    // ---------------------------------------------------------------- 8.3 #8 release 조건 하나씩
    function test_release_failsWithoutGuarantee() public {
        _toFunded();
        vm.prank(civil);
        escrow.confirmOpposability(B + 1 days);
        vm.warp(B + 1 days);
        _beat();
        vm.expectRevert("no guarantee");
        escrow.release();
    }

    function test_release_failsWithoutOpposability() public {
        _toFunded();
        _approveGuarantee();
        _beat();
        vm.expectRevert("not opposable");
        escrow.release();
    }

    function test_release_failsOnTaxArrears() public {
        _toReleasable();
        vm.prank(taxOracle);
        registry.setTaxArrears(landlord, true);
        vm.expectRevert("tax arrears");
        escrow.release();
    }

    function test_release_failsWhenNotFunded() public {
        _signBoth();
        vm.expectRevert("bad state");
        escrow.release();
    }

    // ---------------------------------------------------------------- Factory (8.6 설계 포인트)
    function test_factory_onlyBroker() public {
        vm.prank(stranger);
        vm.expectRevert("not broker");
        factory.createEscrow(PID, landlord, tenant, DEPOSIT, B, E, DOC);
    }

    function test_factory_onlyOneActiveEscrowPerProperty() public {
        vm.prank(broker);
        vm.expectRevert("active contract exists");
        factory.createEscrow(PID, landlord, tenant, DEPOSIT, B, E, DOC);

        // 이전 계약이 종료되면 새 계약 허용
        vm.warp(block.timestamp + 8 days);
        escrow.expire();
        JeonseEscrow e2 = _create(landlord, tenant);
        assertEq(factory.activeEscrow(PID), address(e2));
    }

    function test_factory_rejectsTaxArrearsLandlord() public {
        vm.prank(taxOracle);
        registry.setTaxArrears(landlord, true);
        vm.prank(broker);
        vm.expectRevert("tax arrears");
        factory.createEscrow(PID, landlord, tenant, DEPOSIT, B, E, DOC);
    }

    function test_factory_rejectsIneligibleProperty() public {
        bytes32 id2 = keccak256("p2");
        vm.prank(registryOracle);
        registry.registerProperty(id2, H0, 0, 1); // HUG 보증 가능 플래그 없음
        vm.prank(broker);
        vm.expectRevert("not eligible");
        factory.createEscrow(id2, landlord, tenant, DEPOSIT, B, E, DOC);
        vm.prank(broker);
        vm.expectRevert("not eligible");
        factory.createEscrow(keccak256("unknown"), landlord, tenant, DEPOSIT, B, E, DOC);
    }

    function test_deposit_requiresBothSignatures_andCap() public {
        vm.prank(landlord);
        escrow.sign();
        vm.startPrank(tenant);
        krw.approve(address(escrow), type(uint256).max);
        vm.expectRevert("not signed");
        escrow.depositFunds(DOWN);
        vm.stopPrank();
        vm.prank(tenant);
        escrow.sign();
        vm.prank(tenant);
        vm.expectRevert("over deposit");
        escrow.depositFunds(DEPOSIT + 1);
    }

    event RightsChanged(bytes32 indexed id, bytes32 oldHash, bytes32 newHash, uint64 receiptNo);
    event Refunded(address indexed tenant, uint256 amount, JeonseEscrow.RefundReason reason);
}
