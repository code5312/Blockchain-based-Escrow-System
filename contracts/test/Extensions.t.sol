// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Base} from "./Base.t.sol";
import {JeonseEscrow} from "../src/JeonseEscrow.sol";

/// @dev 설계서 9장 "확장" 함수 6종: 같은 패턴(상태 먼저 변경, 조건 검사, 마지막에 전송)을 지키는지 검증.
contract ExtensionsTest is Base {
    // ================================================================ cancelByTenant / cancelByLandlord
    function test_cancelByTenant_forfeitsDownPaymentToLandlord() public {
        _signBoth();
        _fund(DOWN);
        uint256 l0 = _bal(landlord);
        uint256 t0 = _bal(tenant);
        vm.prank(tenant);
        escrow.cancelByTenant();
        assertEq(_bal(landlord), l0 + DOWN); // 계약금 포기
        assertEq(_bal(tenant), t0);
        assertEq(_bal(address(escrow)), 0);
        assertEq(uint8(_state()), uint8(JeonseEscrow.State.Cancelled));
        assertTrue(escrow.isFinished());
    }

    function test_cancelByLandlord_paysDoubleToTenant() public {
        _signBoth();
        _fund(DOWN);
        vm.prank(landlord);
        krw.approve(address(escrow), DOWN);
        uint256 l0 = _bal(landlord);
        uint256 t0 = _bal(tenant);
        vm.prank(landlord);
        escrow.cancelByLandlord();
        // t0는 계약금을 낸 뒤 시점. 임차인은 배액(계약금 + 같은 금액)을 받는다.
        assertEq(_bal(tenant), t0 + 2 * DOWN);
        assertEq(_bal(landlord), l0 - DOWN); // 임대인은 자기 돈을 추가로 계약금만큼 부담
        assertEq(_bal(address(escrow)), 0);
        assertEq(uint8(_state()), uint8(JeonseEscrow.State.Cancelled));
    }

    function test_cancelByLandlord_netEffectIsDoubleDownPayment() public {
        uint256 t0 = _bal(tenant);
        _signBoth();
        _fund(DOWN);
        vm.prank(landlord);
        krw.approve(address(escrow), DOWN);
        vm.prank(landlord);
        escrow.cancelByLandlord();
        assertEq(_bal(tenant), t0 + DOWN); // 처음 대비 +계약금(=배액 상환에서 원금 제외)
    }

    function test_cancelByLandlord_revertsWithoutAllowance_andLeavesStateUntouched() public {
        _signBoth();
        _fund(DOWN);
        vm.prank(landlord);
        vm.expectRevert(); // allowance 없음
        escrow.cancelByLandlord();
        assertEq(uint8(_state()), uint8(JeonseEscrow.State.Created));
        assertEq(escrow.funded(), DOWN);
        assertEq(_bal(address(escrow)), DOWN);
    }

    function test_cancel_notAfterBalanceDate() public {
        _signBoth();
        _fund(DOWN);
        vm.warp(B);
        vm.prank(tenant);
        vm.expectRevert("performance begun");
        escrow.cancelByTenant();
        vm.prank(landlord);
        vm.expectRevert("performance begun");
        escrow.cancelByLandlord();
    }

    function test_cancel_notAfterFundedOrUnsigned() public {
        vm.prank(tenant);
        vm.expectRevert("not signed");
        escrow.cancelByTenant();
        _toFunded();
        vm.prank(tenant);
        vm.expectRevert("bad state");
        escrow.cancelByTenant();
    }

    function test_cancel_freesPropertyForNewContract() public {
        _signBoth();
        _fund(DOWN);
        vm.prank(tenant);
        escrow.cancelByTenant();
        JeonseEscrow e2 = _create(landlord, makeAddr("tenant2"));
        assertEq(factory.activeEscrow(PID), address(e2));
    }

    // ================================================================ assumeLease
    function test_assumeLease_newOwnerTakesOver_andGetsReturnObligation() public {
        _toActive();
        address newOwner = makeAddr("newOwner");
        vm.prank(registryOracle);
        escrow.proposeLandlordChange(newOwner);
        assertEq(escrow.pendingLandlord(), newOwner);
        vm.expectEmit(true, true, false, false, address(escrow));
        emit LeaseAssumed(landlord, newOwner);
        vm.prank(newOwner);
        escrow.assumeLease();
        assertEq(escrow.landlord(), newOwner);
        assertEq(escrow.pendingLandlord(), address(0));

        // 이전 임대인은 더 이상 반환 의무자가 아니다
        vm.prank(landlord);
        vm.expectRevert("unauthorized");
        escrow.depositReturn();
        // 새 임대인이 반환금 예치 → 임차인 확인 → 종료
        vm.prank(bank);
        krw.mint(newOwner, DEPOSIT);
        vm.startPrank(newOwner);
        krw.approve(address(escrow), DEPOSIT);
        escrow.depositReturn();
        vm.stopPrank();
        uint256 t0 = _bal(tenant);
        vm.prank(tenant);
        escrow.confirmMoveOut();
        assertEq(_bal(tenant), t0 + DEPOSIT);
        assertEq(uint8(_state()), uint8(JeonseEscrow.State.Closed));
    }

    function test_assumeLease_requiresRegistryOracleAndMatchingNewOwner() public {
        _toActive();
        address newOwner = makeAddr("newOwner");
        vm.prank(newOwner);
        vm.expectRevert("unauthorized"); // 새 소유자가 스스로 지정할 수 없다
        escrow.proposeLandlordChange(newOwner);
        vm.prank(landlord);
        vm.expectRevert("unauthorized");
        escrow.proposeLandlordChange(newOwner);

        vm.prank(registryOracle);
        escrow.proposeLandlordChange(newOwner);
        vm.prank(stranger);
        vm.expectRevert("unauthorized"); // 지정된 새 소유자만 서명 가능
        escrow.assumeLease();
    }

    function test_assumeLease_onlyAfterOpposability_andNotAfterReturnDeposited() public {
        _toFunded();
        vm.prank(registryOracle);
        vm.expectRevert("bad state"); // Active 아님
        escrow.proposeLandlordChange(makeAddr("n"));

        escrow = _freshActive();
        vm.startPrank(landlord);
        krw.approve(address(escrow), DEPOSIT);
        escrow.depositReturn();
        vm.stopPrank();
        vm.prank(registryOracle);
        vm.expectRevert("return deposited");
        escrow.proposeLandlordChange(makeAddr("n"));
    }

    function test_assumeLease_badTargetsRejected() public {
        _toActive();
        vm.startPrank(registryOracle);
        vm.expectRevert("bad landlord");
        escrow.proposeLandlordChange(address(0));
        vm.expectRevert("bad landlord");
        escrow.proposeLandlordChange(landlord);
        vm.expectRevert("bad landlord");
        escrow.proposeLandlordChange(tenant);
        vm.stopPrank();
    }

    // ================================================================ mutualTerminate
    function test_mutualTerminate_pullsEndDateForward() public {
        _toActive();
        uint64 newEnd = uint64(block.timestamp + 30 days);
        vm.prank(landlord);
        escrow.proposeTermination(newEnd);
        assertEq(escrow.endDate(), E); // 한쪽 제안만으로는 변경 없음
        vm.prank(landlord);
        escrow.acceptTermination(); // 제안자가 스스로 수락해도 상대 동의가 없으므로 미반영
        assertEq(escrow.endDate(), E);
        vm.expectEmit(false, false, false, true, address(escrow));
        emit EndDateChanged(E, newEnd);
        vm.prank(tenant);
        escrow.acceptTermination();
        assertEq(escrow.endDate(), newEnd);
        assertEq(escrow.terminationEnd(), 0);

        // 만기 반환 흐름: 새 만기+30일 이후 HUG 대위변제 가능
        vm.prank(hug);
        krw.approve(address(escrow), DEPOSIT);
        vm.warp(newEnd + 30 days + 1);
        vm.prank(hug);
        escrow.subrogate();
        assertEq(uint8(_state()), uint8(JeonseEscrow.State.Subrogated));
    }

    function test_mutualTerminate_cannotExtendOrNoProposal() public {
        _toActive();
        vm.prank(landlord);
        vm.expectRevert("bad end");
        escrow.proposeTermination(E); // 앞당기는 것만 허용
        vm.prank(landlord);
        vm.expectRevert("bad end");
        escrow.proposeTermination(E + 1);
        vm.prank(tenant);
        vm.expectRevert("no proposal");
        escrow.acceptTermination();
    }

    function test_mutualTerminate_newProposalResetsApprovals() public {
        _toActive();
        vm.prank(landlord);
        escrow.proposeTermination(E - 10 days);
        vm.prank(tenant);
        escrow.proposeTermination(E - 20 days); // 임차인이 조건 변경 → 임대인 동의가 무효
        vm.prank(tenant);
        escrow.acceptTermination();
        assertEq(escrow.endDate(), E); // 아직 임대인 미동의
        vm.prank(landlord);
        escrow.acceptTermination();
        assertEq(escrow.endDate(), E - 20 days);
    }

    // ================================================================ confirmMoveOutByRecord
    function test_confirmMoveOutByRecord_tenantInactive() public {
        _toActive();
        vm.startPrank(landlord);
        krw.approve(address(escrow), DEPOSIT);
        escrow.depositReturn();
        vm.stopPrank();

        // 기록이 없으면 누구도 대신 종료할 수 없다
        vm.prank(stranger);
        vm.expectRevert("no move-out record");
        escrow.confirmMoveOutByRecord();

        vm.prank(civil);
        escrow.recordMoveOut(uint64(block.timestamp));
        uint256 t0 = _bal(tenant);
        vm.prank(stranger); // 누구나 종료 처리, 돈은 임차인에게만 간다
        escrow.confirmMoveOutByRecord();
        assertEq(_bal(tenant), t0 + DEPOSIT);
        assertEq(_bal(stranger), 0);
        assertEq(uint8(_state()), uint8(JeonseEscrow.State.Closed));
    }

    function test_confirmMoveOutByRecord_requiresReturnDeposited() public {
        _toActive();
        vm.prank(civil);
        escrow.recordMoveOut(uint64(block.timestamp));
        vm.expectRevert("not deposited"); // 임대인 반환금 예치 전에는 종료 불가
        escrow.confirmMoveOutByRecord();
    }

    function test_recordMoveOut_rejectsFutureOrZero() public {
        _toActive();
        vm.startPrank(civil);
        vm.expectRevert("bad time");
        escrow.recordMoveOut(0);
        vm.expectRevert("bad time");
        escrow.recordMoveOut(uint64(block.timestamp + 1));
        vm.stopPrank();
    }

    // ================================================================ renew
    function test_renew_extensionWithoutIncrease_immediate() public {
        _toActive();
        vm.prank(landlord);
        escrow.proposeRenewal(E + 365 days, 0);
        vm.prank(tenant);
        escrow.acceptRenewal();
        assertEq(escrow.endDate(), E + 365 days);
        assertEq(escrow.deposit(), DEPOSIT);
        (uint64 ne,,,,,,,,) = escrow.renewal();
        assertEq(ne, 0);
    }

    function test_renew_withIncrease_goesThroughSameReleaseConditions() public {
        _toActive();
        uint256 extra = 30_000_000;
        uint64 newEnd = E + 730 days;
        vm.prank(tenant);
        escrow.proposeRenewal(newEnd, extra);
        vm.prank(landlord);
        escrow.acceptRenewal();
        (,,,, bool open,,,,) = escrow.renewal();
        assertTrue(open);

        // 증액분 예치
        vm.startPrank(tenant);
        krw.approve(address(escrow), extra);
        escrow.depositRenewalFunds(extra);
        vm.stopPrank();
        assertEq(_bal(address(escrow)), extra);

        // 조건 미충족 단계별 확인 (보증 → 대항력 순)
        vm.expectRevert("no guarantee");
        escrow.releaseRenewal();
        vm.prank(hug);
        escrow.approveRenewalGuarantee(keccak256("c2"));
        vm.expectRevert("not opposable");
        escrow.releaseRenewal();
        vm.prank(civil);
        escrow.confirmRenewalOpposability(uint64(block.timestamp + 1 days));
        _beat();
        vm.expectRevert("not opposable");
        escrow.releaseRenewal();
        vm.warp(block.timestamp + 1 days);
        _beat();

        uint256 l0 = _bal(landlord);
        escrow.releaseRenewal();
        assertEq(_bal(landlord), l0 + extra);
        assertEq(escrow.deposit(), DEPOSIT + extra);
        assertEq(escrow.endDate(), newEnd);
        assertEq(_bal(address(escrow)), 0);
    }

    function test_renew_rightsChangedBlocksReleaseAndAnyoneCanCancelRefund() public {
        _toActive();
        uint256 extra = 10_000_000;
        vm.prank(landlord);
        escrow.proposeRenewal(E + 365 days, extra);
        vm.prank(tenant);
        escrow.acceptRenewal();
        vm.startPrank(tenant);
        krw.approve(address(escrow), extra);
        escrow.depositRenewalFunds(extra);
        vm.stopPrank();
        vm.prank(hug);
        escrow.approveRenewalGuarantee(keccak256("c2"));
        vm.prank(civil);
        escrow.confirmRenewalOpposability(uint64(block.timestamp));
        _rightsChange(150); // 증액 합의 이후 근저당 설정
        _beat();
        vm.expectRevert("rights changed");
        escrow.releaseRenewal();

        uint256 t0 = _bal(tenant);
        vm.prank(stranger); // 권리 변동 시 누구나 취소 가능, 돈은 임차인에게만
        escrow.cancelRenewal();
        assertEq(_bal(tenant), t0 + extra);
        assertEq(_bal(address(escrow)), 0);
        assertEq(escrow.deposit(), DEPOSIT); // 기존 보증금·만기는 그대로
        assertEq(escrow.endDate(), E);
    }

    function test_renew_cancelPermissions() public {
        _toActive();
        vm.prank(landlord);
        escrow.proposeRenewal(E + 365 days, 5_000_000);
        vm.prank(stranger);
        vm.expectRevert("unauthorized");
        escrow.cancelRenewal(); // 정상 상태에서 제3자는 취소 불가
        vm.prank(tenant);
        escrow.acceptRenewal();
        vm.startPrank(tenant);
        krw.approve(address(escrow), 5_000_000);
        escrow.depositRenewalFunds(1_000_000);
        vm.stopPrank();
        vm.prank(landlord);
        vm.expectRevert("unauthorized"); // 임대인은 예치 후 일방 취소 불가
        escrow.cancelRenewal();
        uint256 t0 = _bal(tenant);
        vm.prank(tenant); // 임차인은 언제든 취소, 예치분 환급
        escrow.cancelRenewal();
        assertEq(_bal(tenant), t0 + 1_000_000);
        assertEq(_bal(address(escrow)), 0);
    }

    function test_renew_guards() public {
        _toActive();
        vm.prank(landlord);
        vm.expectRevert("bad end");
        escrow.proposeRenewal(E, 0);
        vm.prank(landlord);
        escrow.proposeRenewal(E + 1, 1);
        vm.prank(tenant);
        vm.expectRevert("renewal pending");
        escrow.proposeRenewal(E + 2, 1);
        vm.prank(tenant);
        vm.expectRevert("not open"); // 합의 전 예치 불가
        escrow.depositRenewalFunds(1);
        // 합의 전(예치 0) 단계에서는 제안자가 자기 제안을 취소할 수 있다
        vm.prank(landlord);
        escrow.cancelRenewal();
        (uint64 ne,,,,,,,,) = escrow.renewal();
        assertEq(ne, 0);
        vm.prank(landlord);
        vm.expectRevert("no proposal"); // 이미 취소됨
        escrow.cancelRenewal();
    }

    function test_renew_pendingFundsReturnedOnClose() public {
        _toActive();
        uint256 extra = 7_000_000;
        vm.prank(landlord);
        escrow.proposeRenewal(E + 365 days, extra);
        vm.prank(tenant);
        escrow.acceptRenewal();
        vm.startPrank(tenant);
        krw.approve(address(escrow), extra);
        escrow.depositRenewalFunds(extra);
        vm.stopPrank();
        // 임대인이 반환금을 예치하고 임차인이 퇴거 확인 → 증액 예치분도 함께 환급되어 에스크로에 남지 않는다
        vm.startPrank(landlord);
        krw.approve(address(escrow), DEPOSIT);
        escrow.depositReturn();
        vm.stopPrank();
        uint256 t0 = _bal(tenant);
        vm.prank(tenant);
        escrow.confirmMoveOut();
        assertEq(_bal(tenant), t0 + DEPOSIT + extra);
        assertEq(_bal(address(escrow)), 0);
    }

    function test_renew_pendingFundsReturnedOnSubrogation() public {
        _toActive();
        uint256 extra = 7_000_000;
        vm.prank(landlord);
        escrow.proposeRenewal(E + 365 days, extra);
        vm.prank(tenant);
        escrow.acceptRenewal();
        vm.startPrank(tenant);
        krw.approve(address(escrow), extra);
        escrow.depositRenewalFunds(extra);
        vm.stopPrank();
        vm.prank(hug);
        krw.approve(address(escrow), DEPOSIT);
        vm.warp(E + 30 days + 1);
        uint256 t0 = _bal(tenant);
        vm.prank(hug);
        escrow.subrogate();
        assertEq(_bal(tenant), t0 + DEPOSIT + extra);
        assertEq(_bal(address(escrow)), 0);
    }

    function test_renew_notAfterReturnDeposited() public {
        _toActive();
        vm.startPrank(landlord);
        krw.approve(address(escrow), DEPOSIT);
        escrow.depositReturn();
        vm.stopPrank();
        vm.prank(landlord);
        vm.expectRevert("return deposited");
        escrow.proposeRenewal(E + 1, 0);
        vm.prank(landlord);
        vm.expectRevert("return deposited");
        escrow.proposeTermination(E - 1);
    }

    // ----------------------------------------------------------------
    function _freshActive() internal returns (JeonseEscrow e) {
        // 동일 매물에 대해 기존 계약을 종료시키고 새 계약을 Active까지 진행
        vm.warp(block.timestamp + 8 days);
        // 기존 escrow가 Funded이므로 환불 후 새 계약
        escrow.refund();
        B = uint64(block.timestamp + 10 days);
        E = B + 730 days;
        escrow = _create(landlord, tenant);
        _toActive();
        e = escrow;
    }

    event LeaseAssumed(address indexed oldLandlord, address indexed newLandlord);
    event EndDateChanged(uint64 oldEnd, uint64 newEnd);
}
