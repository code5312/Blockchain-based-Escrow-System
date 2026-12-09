// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Base} from "./Base.t.sol";
import {JeonseEscrow} from "../src/JeonseEscrow.sol";
import {PropertyRegistry} from "../src/PropertyRegistry.sol";

/// @dev 설계서 8.5 오라클 인터페이스: Heartbeat, receiptNo 단조 증가, EIP-712 서명.
contract OracleTest is Base {
    // ---------------------------------------------------------------- Heartbeat
    function test_heartbeat_expiry_makesReleaseFail_thenRecovers() public {
        _toReleasable();
        // 마지막 생존 신호에서 10분 이내: 통과 가능
        assertTrue(registry.isFresh());
        vm.warp(block.timestamp + TTL); // 정확히 10분: 아직 신선
        assertTrue(registry.isFresh());
        vm.warp(block.timestamp + 1); // 10분 초과
        assertFalse(registry.isFresh());
        vm.expectRevert("oracle stale");
        escrow.release();

        // 오라클 복구 후 재시도
        _beat();
        escrow.release();
        assertEq(uint8(_state()), uint8(JeonseEscrow.State.Active));
    }

    function test_heartbeat_oneStaleOracleIsEnoughToBlock() public {
        _toReleasable();
        vm.warp(block.timestamp + 6 minutes);
        vm.prank(registryOracle);
        registry.heartbeat(); // 등기소만 갱신
        vm.warp(block.timestamp + 6 minutes); // 국세청은 12분 경과
        assertFalse(registry.isFresh());
        vm.expectRevert("oracle stale");
        escrow.release();
    }

    function test_heartbeat_neverSent_isNotFresh() public {
        PropertyRegistry r2 = new PropertyRegistry(registryOracle, taxOracle, hug, TTL);
        assertFalse(r2.isFresh());
    }

    function test_heartbeat_onlyRegistryAndTaxOracle() public {
        vm.prank(civil);
        vm.expectRevert("unauthorized");
        registry.heartbeat();
        vm.prank(stranger);
        vm.expectRevert("unauthorized");
        registry.heartbeat();
    }

    function test_heartbeat_emitsEvent() public {
        vm.expectEmit(true, false, false, true, address(registry));
        emit Heartbeat(registryOracle, uint64(block.timestamp));
        vm.prank(registryOracle);
        registry.heartbeat();
    }

    // ---------------------------------------------------------------- updateRights 순서·재전송
    function test_updateRights_rejectsReplayAndReorder() public {
        _rightsChange(105);
        (, , uint64 last,,) = registry.props(PID);
        assertEq(last, 105);

        vm.startPrank(registryOracle);
        vm.expectRevert("stale"); // 같은 번호 재전송
        registry.updateRights(PID, H1, 1, 105);
        vm.expectRevert("stale"); // 순서가 뒤바뀐 메시지
        registry.updateRights(PID, H0, 0, 104);
        vm.expectRevert("stale"); // 초기 접수번호(100)도 불가
        registry.updateRights(PID, H0, 0, 100);
        vm.stopPrank();

        // 상태는 바뀌지 않았다
        (bytes32 h,,,,) = registry.props(PID);
        assertEq(h, H1);
        // 더 큰 번호는 허용
        vm.prank(registryOracle);
        registry.updateRights(PID, H0, 0, 106);
    }

    function test_updateRights_unknownPropertyIsStale() public {
        vm.prank(registryOracle);
        vm.expectRevert("stale");
        registry.updateRights(keccak256("none"), H1, 0, 999);
    }

    function test_registerProperty_twiceReverts() public {
        vm.prank(registryOracle);
        vm.expectRevert("exists");
        registry.registerProperty(PID, H1, 0, 200);
    }

    function test_setEligibility_requiresRegisteredProperty_andPersists() public {
        bytes32 id2 = keccak256("p2");
        vm.prank(hug);
        vm.expectRevert("no property"); // 등록 전 설정 → 덮어쓰기 문제 원천 차단
        registry.setEligibility(id2, true);

        vm.prank(registryOracle);
        registry.registerProperty(id2, H0, 0, 1);
        vm.prank(hug);
        registry.setEligibility(id2, true);
        (,,, bool eligible,) = registry.props(id2);
        assertTrue(eligible);

        // 권리 갱신이 eligible을 지우지 않는다
        vm.prank(registryOracle);
        registry.updateRights(id2, H1, 0, 2);
        (,,, eligible,) = registry.props(id2);
        assertTrue(eligible);
    }

    // ---------------------------------------------------------------- EIP-712
    function _sig(uint256 pk, bytes32 structHash) internal view returns (bytes memory) {
        bytes32 digest = keccak256(abi.encodePacked("\x19\x01", registry.domainSeparator(), structHash));
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(pk, digest);
        return abi.encodePacked(r, s, v);
    }

    function _rightsSig(uint256 pk, bytes32 h, uint256 debt, uint64 no) internal view returns (bytes memory) {
        return _sig(pk, keccak256(abi.encode(registry.RIGHTS_UPDATE_TYPEHASH(), PID, h, debt, no)));
    }

    function test_sig_updateRights_anyoneCanSubmit() public {
        bytes memory sig = _rightsSig(REGISTRY_PK, H1, 150_000_000, 101);
        vm.prank(stranger); // 제출자는 누구여도 서명자가 기록 주체
        registry.updateRightsBySig(PID, H1, 150_000_000, 101, sig);
        (bytes32 h, uint256 debt, uint64 no,,) = registry.props(PID);
        assertEq(h, H1);
        assertEq(debt, 150_000_000);
        assertEq(no, 101);
    }

    function test_sig_updateRights_replayAndReorderRejected() public {
        bytes memory s101 = _rightsSig(REGISTRY_PK, H1, 1, 101);
        bytes memory s102 = _rightsSig(REGISTRY_PK, H0, 0, 102);
        registry.updateRightsBySig(PID, H0, 0, 102, s102);
        vm.expectRevert("stale"); // 순서 역전
        registry.updateRightsBySig(PID, H1, 1, 101, s101);
        vm.expectRevert("stale"); // 재전송
        registry.updateRightsBySig(PID, H0, 0, 102, s102);
    }

    function test_sig_updateRights_wrongSignerOrTamperedRejected() public {
        // 국세청 키로 서명 → 등기소 권한 없음
        bytes memory bad = _rightsSig(TAX_PK, H1, 1, 101);
        vm.expectRevert("bad signature");
        registry.updateRightsBySig(PID, H1, 1, 101, bad);
        // 서명 후 값 변조
        bytes memory ok = _rightsSig(REGISTRY_PK, H1, 1, 101);
        vm.expectRevert("bad signature");
        registry.updateRightsBySig(PID, H1, 2, 101, ok);
        vm.expectRevert("bad signature");
        registry.updateRightsBySig(PID, H0, 1, 101, ok);
        // 서명을 다른 receiptNo에 재사용
        vm.expectRevert("bad signature");
        registry.updateRightsBySig(PID, H1, 1, 999, ok);
    }

    function test_sig_registerAndRightsHaveSeparateTypehashes() public {
        bytes32 id2 = keccak256("p2");
        bytes memory regSig = _sig(
            REGISTRY_PK, keccak256(abi.encode(registry.REGISTRATION_TYPEHASH(), id2, H0, uint256(0), uint64(7)))
        );
        // 등록 서명으로 갱신을 시도할 수 없다 (타입 혼동 방지)
        vm.prank(registryOracle);
        registry.registerProperty(id2, H0, 0, 1);
        vm.expectRevert("bad signature");
        registry.updateRightsBySig(id2, H0, 0, 7, regSig);
    }

    function test_sig_registerProperty() public {
        bytes32 id2 = keccak256("p2");
        bytes memory sig = _sig(
            REGISTRY_PK, keccak256(abi.encode(registry.REGISTRATION_TYPEHASH(), id2, H0, uint256(5), uint64(9)))
        );
        registry.registerPropertyBySig(id2, H0, 5, 9, sig);
        (,, uint64 no,, bool exists) = registry.props(id2);
        assertTrue(exists);
        assertEq(no, 9);
        vm.expectRevert("exists");
        registry.registerPropertyBySig(id2, H0, 5, 9, sig);
    }

    function test_sig_taxArrears_nonceMonotonic() public {
        bytes memory s1 = _sig(TAX_PK, keccak256(abi.encode(registry.TAX_UPDATE_TYPEHASH(), landlord, true, uint64(1))));
        bytes memory s2 =
            _sig(TAX_PK, keccak256(abi.encode(registry.TAX_UPDATE_TYPEHASH(), landlord, false, uint64(2))));
        registry.setTaxArrearsBySig(landlord, false, 2, s2);
        assertFalse(registry.taxArrears(landlord));
        // 나중에 도착한 옛 메시지(체납=true, nonce 1)가 최신 상태를 덮어쓰면 안 된다
        vm.expectRevert("stale");
        registry.setTaxArrearsBySig(landlord, true, 1, s1);
        vm.expectRevert("stale"); // 재전송
        registry.setTaxArrearsBySig(landlord, false, 2, s2);
        assertFalse(registry.taxArrears(landlord));
    }

    function test_sig_taxArrears_wrongSignerRejected() public {
        bytes memory s = _sig(REGISTRY_PK, keccak256(abi.encode(registry.TAX_UPDATE_TYPEHASH(), landlord, true, uint64(1))));
        vm.expectRevert("bad signature");
        registry.setTaxArrearsBySig(landlord, true, 1, s);
    }

    function test_sig_malformedSignatureReverts() public {
        vm.expectRevert();
        registry.updateRightsBySig(PID, H1, 1, 101, hex"1234");
    }

    event Heartbeat(address indexed oracle, uint64 at);
}
