// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {PropertyRegistry} from "../src/PropertyRegistry.sol";
import {EscrowFactory} from "../src/EscrowFactory.sol";
import {JeonseEscrow, EscrowTiming} from "../src/JeonseEscrow.sol";
import {ReentrantToken} from "./mocks/ReentrantToken.sol";
import {Attacker} from "./mocks/Attacker.sol";

/// @dev 설계서 8.6: 토큰 전송 전에 상태를 먼저 바꾸는 CEI 순서가 재진입을 막는지, 악성 토큰 목으로 검증한다.
contract ReentrancyTest is Test {
    address internal registryOracle = makeAddr("registryOracle");
    address internal taxOracle = makeAddr("taxOracle");
    address internal hug = makeAddr("hug");
    address internal civil = makeAddr("civil");
    address internal admin = makeAddr("admin");
    address internal broker = makeAddr("broker");
    address internal honest = makeAddr("honest");

    ReentrantToken internal token;
    PropertyRegistry internal registry;
    EscrowFactory internal factory;

    bytes32 internal constant PID = keccak256("pid");
    bytes32 internal constant H0 = keccak256("h0");
    bytes32 internal constant H1 = keccak256("h1");
    uint256 internal constant DEPOSIT = 1000;
    uint64 internal B;
    uint64 internal E;

    function setUp() public {
        vm.warp(1_800_000_000);
        token = new ReentrantToken();
        registry = new PropertyRegistry(registryOracle, taxOracle, hug, 10 minutes);
        factory = new EscrowFactory(registry, token, hug, civil, admin, EscrowTiming(7 days, 7 days, 30 days));
        vm.prank(admin);
        factory.setBroker(broker, true);
        vm.prank(registryOracle);
        registry.registerProperty(PID, H0, 0, 1);
        vm.prank(hug);
        registry.setEligibility(PID, true);
        _beat();
        B = uint64(block.timestamp + 10 days);
        E = B + 730 days;
    }

    function _beat() internal {
        vm.prank(registryOracle);
        registry.heartbeat();
        vm.prank(taxOracle);
        registry.heartbeat();
    }

    function _escrow(address l, address t) internal returns (JeonseEscrow e) {
        vm.prank(broker);
        e = JeonseEscrow(factory.createEscrow(PID, l, t, DEPOSIT, B, E, keccak256("doc")));
    }

    uint256 internal constant SURPLUS = 5000;

    /// 에스크로에 정당한 예치금 외 잉여 토큰을 둔다(기부 등). 재진입 이중 지급이 가능했다면 여기서 빠져나간다.
    function _seedSurplus(JeonseEscrow e) internal {
        token.mint(address(e), SURPLUS);
    }

    function _call(Attacker a, address target, bytes memory data) internal {
        a.exec(target, data);
    }

    function _approve(Attacker a, address spender) internal {
        _call(a, address(token), abi.encodeCall(token.approve, (spender, type(uint256).max)));
    }

    // ---- refund(): 악성 임차인이 환불금을 받는 순간 재진입 ----
    function test_reentrancy_refund_paysExactlyOnce() public {
        Attacker t = new Attacker();
        JeonseEscrow e = _escrow(honest, address(t));
        token.mint(address(t), DEPOSIT);
        vm.prank(honest);
        e.sign();
        _call(t, address(e), abi.encodeCall(e.sign, ()));
        _approve(t, address(e));
        _call(t, address(e), abi.encodeCall(e.depositFunds, (DEPOSIT)));
        assertEq(token.balanceOf(address(e)), DEPOSIT);

        vm.prank(registryOracle);
        registry.updateRights(PID, H1, 0, 2);

        // 환불금 수령 훅에서 refund 재호출, release 시도, 재예치 시도
        _seedSurplus(e); // 이중 지급이 가능하다면 실제로 빠져나가도록 잉여 토큰을 둔다
        t.queueOnReceive(address(e), abi.encodeCall(e.refund, ()));
        t.queueOnReceive(address(e), abi.encodeCall(e.release, ()));
        t.queueOnReceive(address(e), abi.encodeCall(e.depositFunds, (DEPOSIT)));
        e.refund();

        assertEq(t.attempts(), 3);
        assertEq(t.successes(), 0, "reentrant call must fail");
        assertEq(token.balanceOf(address(t)), DEPOSIT); // 정확히 한 번만 환불
        assertEq(token.balanceOf(address(e)), SURPLUS); // 잉여분은 그대로
        assertEq(uint8(e.state()), uint8(JeonseEscrow.State.Cancelled));
    }

    // ---- release(): 악성 임대인이 보증금을 받는 순간 재진입 ----
    function test_reentrancy_release_paysExactlyOnce() public {
        Attacker l = new Attacker();
        JeonseEscrow e = _escrow(address(l), honest);
        token.mint(honest, DEPOSIT);
        vm.prank(honest);
        token.approve(address(e), type(uint256).max);
        vm.prank(honest);
        e.sign();
        _call(l, address(e), abi.encodeCall(e.sign, ()));
        vm.prank(honest);
        e.depositFunds(DEPOSIT);
        vm.prank(hug);
        e.approveGuarantee(keccak256("c"));
        vm.prank(civil);
        e.confirmOpposability(uint64(block.timestamp));
        _beat();

        _seedSurplus(e);
        l.queueOnReceive(address(e), abi.encodeCall(e.release, ()));
        l.queueOnReceive(address(e), abi.encodeCall(e.refund, ()));
        e.release();

        assertEq(l.successes(), 0, "reentrant call must fail");
        assertEq(token.balanceOf(address(l)), DEPOSIT);
        assertEq(token.balanceOf(address(e)), SURPLUS);
        assertEq(uint8(e.state()), uint8(JeonseEscrow.State.Active));
    }

    // ---- depositFunds(): 전송 직전(from 훅) 재진입으로 초과 예치 시도 ----
    function test_reentrancy_depositFunds_cannotOverfund() public {
        Attacker t = new Attacker();
        JeonseEscrow e = _escrow(honest, address(t));
        token.mint(address(t), DEPOSIT * 3);
        vm.prank(honest);
        e.sign();
        _call(t, address(e), abi.encodeCall(e.sign, ()));
        _approve(t, address(e));

        t.queueOnSend(address(e), abi.encodeCall(e.depositFunds, (DEPOSIT))); // 이미 funded 갱신 후이므로 초과
        _call(t, address(e), abi.encodeCall(e.depositFunds, (DEPOSIT)));

        assertEq(t.successes(), 0);
        assertEq(e.funded(), DEPOSIT);
        assertEq(token.balanceOf(address(e)), DEPOSIT);
        assertEq(uint8(e.state()), uint8(JeonseEscrow.State.Funded));
    }

    // ---- confirmMoveOut(): 악성 임차인이 반환금을 받는 순간 재진입 ----
    function test_reentrancy_confirmMoveOut_paysExactlyOnce() public {
        Attacker t = new Attacker();
        JeonseEscrow e = _escrow(honest, address(t));
        token.mint(address(t), DEPOSIT);
        token.mint(honest, DEPOSIT);
        vm.prank(honest);
        e.sign();
        _call(t, address(e), abi.encodeCall(e.sign, ()));
        _approve(t, address(e));
        _call(t, address(e), abi.encodeCall(e.depositFunds, (DEPOSIT)));
        vm.prank(hug);
        e.approveGuarantee(keccak256("c"));
        vm.prank(civil);
        e.confirmOpposability(uint64(block.timestamp));
        _beat();
        e.release();
        vm.startPrank(honest);
        token.approve(address(e), type(uint256).max);
        e.depositReturn();
        vm.stopPrank();

        _seedSurplus(e);
        t.queueOnReceive(address(e), abi.encodeCall(e.confirmMoveOut, ()));
        t.queueOnReceive(address(e), abi.encodeCall(e.confirmMoveOutByRecord, ()));
        _call(t, address(e), abi.encodeCall(e.confirmMoveOut, ()));

        assertEq(t.successes(), 0);
        assertEq(token.balanceOf(address(t)), DEPOSIT); // 예치(→임대인) 후 반환받은 1회분
        assertEq(token.balanceOf(address(e)), SURPLUS);
    }

    // ---- cancelByLandlord(): 악성 임대인이 배액 지급 중 재진입 ----
    function test_reentrancy_cancelByLandlord_penaltyOnce() public {
        Attacker l = new Attacker();
        JeonseEscrow e = _escrow(address(l), honest);
        token.mint(honest, 100);
        token.mint(address(l), 1000);
        vm.prank(honest);
        token.approve(address(e), type(uint256).max);
        vm.prank(honest);
        e.sign();
        _call(l, address(e), abi.encodeCall(e.sign, ()));
        vm.prank(honest);
        e.depositFunds(100);
        _approve(l, address(e));

        _seedSurplus(e);
        l.queueOnSend(address(e), abi.encodeCall(e.cancelByLandlord, ()));
        l.queueOnSend(address(e), abi.encodeCall(e.refund, ()));
        _call(l, address(e), abi.encodeCall(e.cancelByLandlord, ()));

        assertEq(l.successes(), 0);
        assertEq(token.balanceOf(honest), 200); // 계약금 100 + 배액 100, 정확히 한 번
        assertEq(token.balanceOf(address(l)), 900);
        assertEq(token.balanceOf(address(e)), SURPLUS);
    }

    // ---- subrogate(): 악성 임차인이 대위변제금을 받는 순간 재진입 ----
    function test_reentrancy_subrogate_paysExactlyOnce() public {
        Attacker t = new Attacker();
        JeonseEscrow e = _escrow(honest, address(t));
        token.mint(address(t), DEPOSIT);
        token.mint(hug, DEPOSIT);
        vm.prank(honest);
        e.sign();
        _call(t, address(e), abi.encodeCall(e.sign, ()));
        _approve(t, address(e));
        _call(t, address(e), abi.encodeCall(e.depositFunds, (DEPOSIT)));
        vm.prank(hug);
        e.approveGuarantee(keccak256("c"));
        vm.prank(civil);
        e.confirmOpposability(uint64(block.timestamp));
        _beat();
        e.release();
        vm.prank(hug);
        token.approve(address(e), type(uint256).max);
        vm.warp(E + 31 days);

        _seedSurplus(e);
        t.queueOnReceive(address(e), abi.encodeCall(e.subrogate, ()));
        t.queueOnReceive(address(e), abi.encodeCall(e.confirmMoveOut, ()));
        vm.prank(hug);
        e.subrogate();

        assertEq(t.successes(), 0);
        assertEq(token.balanceOf(address(t)), DEPOSIT);
        assertEq(token.balanceOf(hug), 0); // HUG도 정확히 한 번만 지급
        assertEq(token.balanceOf(address(e)), SURPLUS);
        assertEq(uint8(e.state()), uint8(JeonseEscrow.State.Subrogated));
    }
}
