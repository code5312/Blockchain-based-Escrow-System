// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";

/// @dev 설계서 7.2 rightsHash 인코딩의 교차 언어 검증. 값은 backend/app/rights.py 가 계산한 골든 벡터이며,
///      backend/tests/test_rights.py 도 같은 상수를 확인한다. 한쪽 인코딩이 바뀌면 두 테스트 중 하나가 깨진다.
contract RightsHashTest is Test {
    struct Enc {
        uint8 kind;
        uint256 maxAmount;
        uint64 receiptNo;
    }

    function test_goldenVector_matchesPython() public pure {
        Enc[] memory encs = new Enc[](2);
        encs[0] = Enc(1, 150_000_000, 2); // MORTGAGE
        encs[1] = Enc(2, 5_000, 3); // SEIZURE
        bytes32 h = keccak256(abi.encode("1101-2026-000001", hex"1111111111111111111111111111111111111111111111111111111111111111", uint64(3), encs));
        assertEq(h, 0x97133e33f84b7c44a082b63de77119eaac62594e597b8c01258c4a9f02ec176b);
    }

    function test_propertyId_matchesPython() public pure {
        assertEq(keccak256(bytes("1101-2026-000001")), 0x01fb69dd18128ac5e2c0f8993b60c207d1dfe3ab7f1b04b724a5b1cab67f9d26);
    }
}
