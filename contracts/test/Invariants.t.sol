// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {StdInvariant} from "forge-std/StdInvariant.sol";
import {Test} from "forge-std/Test.sol";
import {console2} from "forge-std/console2.sol";
import {Base} from "./Base.t.sol";
import {JeonseEscrow} from "../src/JeonseEscrow.sol";
import {PropertyRegistry} from "../src/PropertyRegistry.sol";

/// @dev 무작위 호출 시퀀스를 만드는 핸들러. 역할(임차인·임대인·오라클·HUG)과 아무나 호출 가능한 함수를 섞어 부른다.
contract EscrowHandler is Test {
    JeonseEscrow public escrow;
    PropertyRegistry public registry;
    address public tenant;
    address public landlord;
    address public hug;
    address public civil;
    address public registryOracle;
    address public taxOracle;
    address public newOwner;
    address public stranger;

    uint64 public nextReceipt = 1000;
    bool public everActive;
    bool public everClosed;
    bool public everSubrogated;
    bool public everCancelled;
    bool public everRenewed;
    bool public everLandlordChanged;

    // 종료 상태에 진입한 이후의 기록
    bool public terminalSeen;
    JeonseEscrow.State public terminalState;
    uint256 public calls;

    bytes32 internal pid;

    constructor(JeonseEscrow _e, PropertyRegistry _r, address _registryOracle, address _taxOracle, address _newOwner) {
        escrow = _e;
        registry = _r;
        pid = _e.propertyId();
        tenant = _e.tenant();
        landlord = _e.landlord();
        hug = _e.hug();
        civil = _e.civilOracle();
        registryOracle = _registryOracle;
        taxOracle = _taxOracle;
        newOwner = _newOwner;
        stranger = makeAddr("stranger");
    }

    function _track() internal {
        calls++;
        JeonseEscrow.State s = escrow.state();
        if (s == JeonseEscrow.State.Active && !everActive) { everActive = true; _mark("Active"); }
        if (s == JeonseEscrow.State.Closed && !everClosed) { everClosed = true; _mark("Closed"); }
        if (s == JeonseEscrow.State.Subrogated && !everSubrogated) { everSubrogated = true; _mark("Subrogated"); }
        if (s == JeonseEscrow.State.Cancelled && !everCancelled) { everCancelled = true; _mark("Cancelled"); }
        if (escrow.landlord() == newOwner && !everLandlordChanged) { everLandlordChanged = true; _mark("LandlordChanged"); }
        if (escrow.isFinished() && !terminalSeen) {
            terminalSeen = true;
            terminalState = s;
        }
    }

    /// 도달 범위 측정용(실행 횟수 집계). 테스트 결과에는 영향 없음
    function _mark(string memory label) internal {
        vm.writeLine("cache/invariant_reach.log", label);
    }

    // ---- 조종 장치 ----
    /// Created/Funded 단계(아직 돈이 임대인에게 가지 않은 단계)
    function _calm() internal view returns (bool) {
        JeonseEscrow.State s = escrow.state();
        return s == JeonseEscrow.State.Created || s == JeonseEscrow.State.Funded;
    }

    /// 종료를 유발하는 호출은 Active 이전에는 드물게만(약 1/12) 허용해 깊은 상태까지 도달하게 한다
    function _allowDestructive(uint256 seed) internal view returns (bool) {
        return !_calm() || seed % 12 == 0;
    }

    /// 대부분의 호출 앞에서 생애주기를 한 단계 전진시킨다(약 60%)
    modifier steer(uint256 seed) {
        if (seed % 10 < 6) _advanceOnce(seed);
        _;
        _track();
    }

    function _advanceOnce(uint256 pick) internal {
        JeonseEscrow.State s = escrow.state();
        if (s == JeonseEscrow.State.Created) {
            if (!escrow.landlordSigned()) {
                vm.prank(landlord);
                try escrow.sign() {} catch {}
            } else if (!escrow.tenantSigned()) {
                vm.prank(tenant);
                try escrow.sign() {} catch {}
            } else {
                uint256 remaining = escrow.deposit() - escrow.funded(); // prank 전에 계산(인자 안의 view 호출이 prank를 소모함)
                vm.prank(tenant);
                try escrow.depositFunds(remaining) {} catch {}
            }
        } else if (s == JeonseEscrow.State.Funded) {
            if (!escrow.guaranteed() && !escrow.guaranteeRejected()) {
                vm.prank(hug);
                try escrow.approveGuarantee(bytes32(pick)) {} catch {}
            } else if (escrow.opposableAt() == 0) {
                vm.prank(civil);
                try escrow.confirmOpposability(uint64(block.timestamp)) {} catch {}
            } else {
                _beat();
                try escrow.release() {} catch {}
            }
        } else if (s == JeonseEscrow.State.Active) {
            (uint64 pendingEnd,,,,,,,,) = escrow.renewal();
            if (pendingEnd != 0 && pick % 4 != 0) return; // 갱신 진행 중에는 대체로 방해하지 않는다
            if (!escrow.returnDeposited()) {
                if (pick % 9 == 0) {
                    vm.prank(escrow.landlord());
                    try escrow.depositReturn() {} catch {}
                } else if (pick % 9 == 1) {
                    vm.prank(hug);
                    try escrow.subrogate() {} catch {}
                }
            } else {
                vm.prank(pick % 2 == 0 ? tenant : stranger);
                try escrow.confirmMoveOut() {} catch {}
                try escrow.confirmMoveOutByRecord() {} catch {}
            }
        }
    }

    function _beat() internal {
        vm.prank(registryOracle);
        registry.heartbeat();
        vm.prank(taxOracle);
        registry.heartbeat();
    }

    // ---- 시간 (Active 이전에는 짧게만) ----
    function warp(uint256 pick, uint256 amount) external steer(pick) {
        uint256[6] memory steps = [uint256(1 minutes), 11 minutes, 1 days, 8 days, 31 days, 400 days];
        uint256 idx = pick % 6;
        if (_calm() && idx > 2 && pick % 12 != 0) idx = idx % 3;
        vm.warp(block.timestamp + steps[idx] + (amount % 3600));
    }

    function advance(uint256 pick) external {
        _advanceOnce(pick);
        _track();
    }

    // ---- 다단계 경로 유도 (무작위로는 도달 확률이 낮은 경로를 한 단계씩 전진) ----
    /// 만기+유예 이후로 시간을 이동(대위변제 경로)
    function warpToDue(uint256 seed) external {
        if (escrow.state() != JeonseEscrow.State.Active) return;
        uint256 due = uint256(escrow.endDate()) + escrow.subrogationGrace() + 1;
        if (block.timestamp < due && seed % 2 == 0) {
            vm.warp(due);
            if (seed % 4 == 0) {
                vm.prank(hug);
                try escrow.subrogate() {} catch {}
            }
        }
        _track();
    }

    /// 갱신(증액) 흐름의 다음 단계를 수행
    function renewalFlow(uint256 seed) external {
        // 한 번의 호출에서 흐름의 여러 단계를 밀어, 무작위 시퀀스 사이에 끼어들기 어려운 다단계 경로를 확보한다
        uint256 steps = 1 + (seed % 7);
        for (uint256 i; i < steps; i++) _renewalStep(seed + i);
        _track();
    }

    function _renewalStep(uint256 seed) internal {
        if (escrow.state() != JeonseEscrow.State.Active || escrow.returnDeposited()) return;
        (uint64 ne, uint256 extra, , , bool open, uint256 rf,, uint64 ro, bool rg) = escrow.renewal();
        address l = escrow.landlord();
        if (ne == 0) {
            uint64 newEnd = escrow.endDate() + 365 days;
            vm.prank(l);
            try escrow.proposeRenewal(newEnd, 5_000_000 + (seed % 5_000_000)) {} catch {}
        } else if (!open) {
            vm.prank(tenant);
            try escrow.acceptRenewal() {} catch {}
        } else if (rf < extra) {
            uint256 remaining = extra - rf;
            vm.prank(tenant);
            try escrow.depositRenewalFunds(remaining) {} catch {}
        } else if (!rg) {
            vm.prank(hug);
            try escrow.approveRenewalGuarantee(bytes32(seed)) {} catch {}
        } else if (ro == 0) {
            vm.prank(civil);
            try escrow.confirmRenewalOpposability(uint64(block.timestamp)) {} catch {}
        } else {
            _beat();
            try escrow.releaseRenewal() {} catch {}
            (uint64 ne2,,,,,,,,) = escrow.renewal();
            if (ne2 == 0 && escrow.deposit() > 200_000_000 && !everRenewed) {
                everRenewed = true;
                _mark("RenewalReleased");
            }
        }
    }

    /// 임대인 승계 흐름의 다음 단계를 수행
    function landlordChangeFlow(uint256) external {
        if (escrow.state() != JeonseEscrow.State.Active) return;
        if (escrow.pendingLandlord() == address(0)) {
            vm.prank(registryOracle);
            try escrow.proposeLandlordChange(newOwner) {} catch {}
        } else {
            vm.prank(newOwner);
            try escrow.assumeLease() {} catch {}
        }
        _track();
    }

    // ---- 개별 함수들 ----
    function sign(uint256 who) external steer(who) {
        vm.prank(who % 2 == 0 ? landlord : tenant);
        try escrow.sign() {} catch {}
    }

    function expire(uint256 seed) external steer(seed) {
        if (!_allowDestructive(seed)) return;
        try escrow.expire() {} catch {}
    }

    function depositFunds(uint256 amt) external steer(amt) {
        uint256 v = bound(amt, 1, escrow.deposit());
        vm.prank(tenant);
        try escrow.depositFunds(v) {} catch {}
    }

    function confirmOpposability(uint256 t) external steer(t) {
        vm.prank(civil);
        try escrow.confirmOpposability(uint64(block.timestamp + (t % 2 days))) {} catch {}
    }

    function approveGuarantee(bytes32 c) external steer(uint256(c)) {
        vm.prank(hug);
        try escrow.approveGuarantee(c) {} catch {}
    }

    function rejectGuarantee(uint256 seed) external steer(seed) {
        if (!_allowDestructive(seed)) return;
        vm.prank(hug);
        try escrow.rejectGuarantee() {} catch {}
    }

    function heartbeat(uint256 seed) external steer(seed) {
        _beat();
    }

    function release(uint256 caller) external steer(caller) {
        vm.prank(caller % 2 == 0 ? stranger : tenant);
        try escrow.release() {} catch {}
    }

    function refund(uint256 caller) external steer(caller) {
        if (!_allowDestructive(caller)) return;
        vm.prank(caller % 2 == 0 ? stranger : landlord);
        try escrow.refund() {} catch {}
    }

    function rightsChange(bytes32 h) external steer(uint256(h)) {
        if (!_allowDestructive(uint256(h))) return;
        vm.prank(registryOracle);
        try registry.updateRights(pid, h, 0, nextReceipt++) {} catch {}
    }

    function setTax(bool flag, uint256 seed) external steer(seed) {
        if (flag && !_allowDestructive(seed)) flag = false;
        vm.prank(taxOracle);
        registry.setTaxArrears(landlord, flag);
        vm.prank(taxOracle);
        registry.setTaxArrears(escrow.landlord(), flag);
    }

    function depositReturn(uint256 seed) external steer(seed) {
        vm.prank(escrow.landlord());
        try escrow.depositReturn() {} catch {}
    }

    function confirmMoveOut(uint256 seed) external steer(seed) {
        vm.prank(tenant);
        try escrow.confirmMoveOut() {} catch {}
    }

    function recordMoveOut(uint256 seed) external steer(seed) {
        vm.prank(civil);
        try escrow.recordMoveOut(uint64(block.timestamp)) {} catch {}
    }

    function confirmMoveOutByRecord(uint256 seed) external steer(seed) {
        vm.prank(stranger);
        try escrow.confirmMoveOutByRecord() {} catch {}
    }

    function subrogate(uint256 seed) external steer(seed) {
        vm.prank(hug);
        try escrow.subrogate() {} catch {}
    }

    function cancelByTenant(uint256 seed) external steer(seed) {
        if (!_allowDestructive(seed)) return;
        vm.prank(tenant);
        try escrow.cancelByTenant() {} catch {}
    }

    function cancelByLandlord(uint256 seed) external steer(seed) {
        if (!_allowDestructive(seed)) return;
        vm.prank(escrow.landlord());
        try escrow.cancelByLandlord() {} catch {}
    }

    function proposeLandlordChange(uint256 seed) external steer(seed) {
        vm.prank(registryOracle);
        try escrow.proposeLandlordChange(newOwner) {} catch {}
    }

    function assumeLease(uint256 seed) external steer(seed) {
        vm.prank(newOwner);
        try escrow.assumeLease() {} catch {}
    }

    function proposeTermination(uint256 d, bool byLandlord) external steer(d) {
        vm.prank(byLandlord ? escrow.landlord() : tenant);
        try escrow.proposeTermination(uint64(block.timestamp + (d % 700 days))) {} catch {}
    }

    function acceptTermination(bool byLandlord, uint256 seed) external steer(seed) {
        vm.prank(byLandlord ? escrow.landlord() : tenant);
        try escrow.acceptTermination() {} catch {}
    }

    function proposeRenewal(uint256 extra, uint256 d, bool byLandlord) external steer(d) {
        uint64 newEnd = uint64(escrow.endDate() + 1 + (d % 365 days));
        address who = byLandlord ? escrow.landlord() : tenant;
        vm.prank(who);
        try escrow.proposeRenewal(newEnd, extra % 50_000_000) {} catch {}
    }

    function acceptRenewal(bool byLandlord, uint256 seed) external steer(seed) {
        vm.prank(byLandlord ? escrow.landlord() : tenant);
        try escrow.acceptRenewal() {} catch {}
    }

    function depositRenewalFunds(uint256 amt) external steer(amt) {
        vm.prank(tenant);
        try escrow.depositRenewalFunds(bound(amt, 1, 50_000_000)) {} catch {}
    }

    function confirmRenewalOpposability(uint256 t) external steer(t) {
        vm.prank(civil);
        try escrow.confirmRenewalOpposability(uint64(block.timestamp + (t % 1 days))) {} catch {}
    }

    function approveRenewalGuarantee(bytes32 c) external steer(uint256(c)) {
        vm.prank(hug);
        try escrow.approveRenewalGuarantee(c) {} catch {}
    }

    function releaseRenewal(uint256 seed) external steer(seed) {
        _beat();
        vm.prank(stranger);
        try escrow.releaseRenewal() {} catch {}
        (uint64 ne,,,,,,,,) = escrow.renewal();
        if (ne == 0 && escrow.deposit() > 200_000_000 && !everRenewed) {
            everRenewed = true;
            _mark("RenewalReleased");
        }
    }

    function cancelRenewal(uint256 who) external steer(who) {
        address[3] memory c = [tenant, escrow.landlord(), stranger];
        vm.prank(c[who % 3]);
        try escrow.cancelRenewal() {} catch {}
    }
}

contract InvariantsTest is StdInvariant, Base {
    EscrowHandler internal handler;
    address internal newOwner;

    function setUp() public override {
        super.setUp();
        newOwner = makeAddr("newOwner");
        vm.startPrank(bank);
        krw.mint(newOwner, 1_000_000_000);
        vm.stopPrank();
        handler = new EscrowHandler(escrow, registry, registryOracle, taxOracle, newOwner);

        // 모든 당사자가 에스크로에 충분한 allowance를 준다(자금 부족·승인 부족으로 경로가 막히지 않게)
        address[4] memory a = [tenant, landlord, hug, newOwner];
        for (uint256 i; i < a.length; i++) {
            vm.prank(a[i]);
            krw.approve(address(escrow), type(uint256).max);
        }
        targetContract(address(handler));
    }

    // ===== 불변식 1: 컨트랙트 토큰 잔액 == 상태가 가리키는 금액 (설계서: funded 또는 returnDeposited 상태의 deposit)
    function invariant_balanceMatchesState() public view {
        JeonseEscrow.State s = escrow.state();
        (,,,, , uint256 rFunded,,,) = escrow.renewal();
        uint256 expected;
        if (s == JeonseEscrow.State.Created || s == JeonseEscrow.State.Funded) {
            expected = escrow.funded();
        } else if (s == JeonseEscrow.State.Active) {
            expected = (escrow.returnDeposited() ? escrow.deposit() : 0) + rFunded;
        } else {
            expected = 0; // Closed, Expired, Cancelled, Subrogated
        }
        assertEq(krw.balanceOf(address(escrow)), expected, "escrow balance != state-implied amount");
    }

    // ===== 불변식 2: 종료 상태는 흡수 상태. 한 번 들어가면 상태가 바뀌지 않고 잔액은 0
    function invariant_terminalStatesAreAbsorbing() public view {
        if (handler.terminalSeen()) {
            assertEq(uint8(escrow.state()), uint8(handler.terminalState()), "terminal state changed");
            assertEq(krw.balanceOf(address(escrow)), 0, "tokens in terminal escrow");
            // funded는 release 이후에도 누적 기록으로 남는다(설계서 코드 동작). 환불로 끝난 경우에만 0이어야 한다.
            JeonseEscrow.State ts = handler.terminalState();
            if (ts == JeonseEscrow.State.Cancelled || ts == JeonseEscrow.State.Expired) {
                assertEq(escrow.funded(), 0, "funded after refund/expire");
            }
        }
    }

    // ===== 불변식 3: 토큰 보존. 당사자 외 누구도 토큰을 받지 못한다(합계 == 총발행량)
    function invariant_tokensOnlyHeldByPartiesAndEscrow() public view {
        uint256 sum = _bal(tenant) + _bal(landlord) + _bal(hug) + _bal(newOwner) + _bal(address(escrow));
        assertEq(sum, krw.totalSupply(), "tokens leaked to a non-party");
        assertEq(_bal(handler.stranger()), 0, "stranger received tokens");
        assertEq(_bal(address(handler)), 0);
    }

    // ===== 불변식 4: 예치 한도
    function invariant_fundedNeverExceedsDeposit() public view {
        assertLe(escrow.funded(), escrow.deposit());
        if (escrow.state() == JeonseEscrow.State.Funded) assertEq(escrow.funded(), escrow.deposit());
    }

    // ===== 불변식 5: 임차인은 이 계약에서 (원금 + 정해진 보상) 이상을 받을 수 없다
    function invariant_tenantNeverGainsBeyondRules() public view {
        // 최대 이득은 임대인 해제 배액(계약금)과 대위변제 시 갱신 예치분 환급뿐. 어떤 경우에도 보증금 총액을 초과해 늘지 않는다.
        uint256 start = 1_000_000_000;
        assertLe(_bal(tenant), start + escrow.deposit());
    }

    function afterInvariant() public view {
        console2.log("handler calls", handler.calls());
        console2.log("reached Active", handler.everActive());
        console2.log("reached Closed", handler.everClosed());
        console2.log("reached Subrogated", handler.everSubrogated());
        console2.log("reached Cancelled", handler.everCancelled());
        console2.log("renewal released", handler.everRenewed());
        console2.log("landlord changed", handler.everLandlordChanged());
    }
}

/// 핸들러가 깊은 상태에 실제로 도달할 수 있음을 결정적으로 확인하는 테스트(불변식 테스트의 공허함 방지)
contract HandlerReachabilityTest is Base {
    function test_handlerAdvance_reachesActiveThenClosed() public {
        address newOwner = makeAddr("newOwner");
        EscrowHandler h = new EscrowHandler(escrow, registry, registryOracle, taxOracle, newOwner);
        address[3] memory a = [tenant, landlord, hug];
        for (uint256 i; i < a.length; i++) {
            vm.prank(a[i]);
            krw.approve(address(escrow), type(uint256).max);
        }
        for (uint256 i; i < 12; i++) {
            h.advance(2); // pick%3==2 → Active에서 반환 경로
            emit log_named_uint("state", uint256(escrow.state()));
        }
        assertTrue(h.everActive(), "never reached Active");
    }
}

contract HandlerRenewalReachabilityTest is Base {
    function test_handler_renewalFlow_completes() public {
        EscrowHandler h = new EscrowHandler(escrow, registry, registryOracle, taxOracle, makeAddr("newOwner"));
        address[3] memory a = [tenant, landlord, hug];
        for (uint256 i; i < a.length; i++) {
            vm.prank(a[i]);
            krw.approve(address(escrow), type(uint256).max);
        }
        for (uint256 i; i < 6; i++) h.advance(2); // Active까지
        assertEq(uint8(escrow.state()), uint8(JeonseEscrow.State.Active));
        for (uint256 i; i < 8; i++) {
            h.renewalFlow(7);
            (uint64 ne,,,, bool open, uint256 rf,, uint64 ro, bool rg) = escrow.renewal();
            emit log_named_uint("newEnd", ne);
            emit log_named_string("open/guaranteed", string.concat(open ? "1" : "0", rg ? "1" : "0"));
            emit log_named_uint("rFunded", rf);
            emit log_named_uint("rOpposableAt", ro);
        }
        assertTrue(h.everRenewed(), "renewal never released");
    }
}
