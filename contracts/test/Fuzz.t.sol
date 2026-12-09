// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Base} from "./Base.t.sol";
import {JeonseEscrow} from "../src/JeonseEscrow.sol";

contract FuzzTest is Base {
    /// 임의의 분할 예치 후 환불: 낸 만큼 정확히 돌려받고 에스크로엔 아무것도 남지 않는다
    function testFuzz_partialDeposit_thenRefund_conservesTokens(uint256 a, uint256 b) public {
        a = bound(a, 1, DEPOSIT - 1);
        b = bound(b, 0, DEPOSIT - a - 1); // 전액 예치(Funded)는 피한다
        _signBoth();
        uint256 t0 = _bal(tenant);
        _fund(a);
        if (b > 0) {
            vm.prank(tenant);
            escrow.depositFunds(b);
        }
        assertEq(_bal(address(escrow)), a + b);
        _rightsChange(101);
        escrow.refund();
        assertEq(_bal(tenant), t0);
        assertEq(_bal(address(escrow)), 0);
    }

    /// 예치 합계는 어떤 분할로도 deposit을 넘을 수 없다
    function testFuzz_cannotOverfund(uint256 a, uint256 b) public {
        a = bound(a, 1, DEPOSIT);
        b = bound(b, 1, type(uint128).max);
        _signBoth();
        _fund(a);
        if (a + b > DEPOSIT) {
            vm.prank(tenant);
            vm.expectRevert(a == DEPOSIT ? bytes("bad state") : bytes("over deposit"));
            escrow.depositFunds(b);
        }
        assertLe(escrow.funded(), DEPOSIT);
    }

    /// 대항력 시각 이전에는 release 불가, 이후에는 가능(경계 포함)
    function testFuzz_release_opposabilityBoundary(uint32 delay) public {
        delay = uint32(bound(delay, 1, 3 days));
        _toFunded();
        _approveGuarantee();
        uint64 at = uint64(block.timestamp + delay);
        vm.prank(civil);
        escrow.confirmOpposability(at);
        vm.warp(at - 1);
        _beat();
        vm.expectRevert("not opposable");
        escrow.release();
        vm.warp(at);
        _beat();
        escrow.release();
        assertEq(uint8(_state()), uint8(JeonseEscrow.State.Active));
    }

    /// receiptNo는 엄격히 증가할 때만 반영된다
    function testFuzz_updateRights_monotonic(uint64 first, uint64 second) public {
        first = uint64(bound(first, 101, type(uint64).max - 1));
        vm.prank(registryOracle);
        registry.updateRights(PID, H1, 1, first);
        vm.prank(registryOracle);
        if (second <= first) {
            vm.expectRevert("stale");
            registry.updateRights(PID, H0, 2, second);
            (bytes32 h,, uint64 no,,) = registry.props(PID);
            assertEq(h, H1);
            assertEq(no, first);
        } else {
            registry.updateRights(PID, H0, 2, second);
            (,, uint64 no,,) = registry.props(PID);
            assertEq(no, second);
        }
    }

    /// 생존 신호 경계: TTL 이내면 신선, 초과면 stale
    function testFuzz_heartbeatTtlBoundary(uint32 dt) public {
        dt = uint32(bound(dt, 0, 1 hours));
        _beat();
        vm.warp(block.timestamp + dt);
        assertEq(registry.isFresh(), dt <= TTL);
    }

    /// 대위변제는 만기+유예 "초과" 시점부터만 가능
    function testFuzz_subrogate_timingBoundary(uint32 dt) public {
        dt = uint32(bound(dt, 0, 60 days));
        _toActive();
        vm.prank(hug);
        krw.approve(address(escrow), DEPOSIT);
        vm.warp(E + dt);
        vm.prank(hug);
        if (dt <= 30 days) {
            vm.expectRevert("not due");
            escrow.subrogate();
        } else {
            escrow.subrogate();
            assertEq(uint8(_state()), uint8(JeonseEscrow.State.Subrogated));
        }
    }
}
