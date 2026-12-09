// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Base} from "./Base.t.sol";
import {JeonseEscrow} from "../src/JeonseEscrow.sol";

/// @dev "권한 없는 주소의 모든 호출 거부" — 접근 제어가 있는 모든 함수를 권한 없는 주소로 호출한다.
contract AccessTest is Base {
    // ---- Registry ----
    function test_registry_allRestrictedFunctionsRejectOutsiders() public {
        address[4] memory outsiders = [stranger, landlord, tenant, broker];
        for (uint256 i; i < outsiders.length; i++) {
            vm.startPrank(outsiders[i]);
            vm.expectRevert("unauthorized");
            registry.registerProperty(keccak256("n"), H0, 0, 1);
            vm.expectRevert("unauthorized");
            registry.updateRights(PID, H1, 0, 500);
            vm.expectRevert("unauthorized");
            registry.setTaxArrears(landlord, true);
            vm.expectRevert("unauthorized");
            registry.setEligibility(PID, false);
            vm.expectRevert("unauthorized");
            registry.heartbeat();
            vm.stopPrank();
        }
    }

    function test_registry_oraclesCannotCallEachOthersFunctions() public {
        vm.startPrank(registryOracle);
        vm.expectRevert("unauthorized");
        registry.setTaxArrears(landlord, true);
        vm.expectRevert("unauthorized");
        registry.setEligibility(PID, false);
        vm.stopPrank();

        vm.startPrank(taxOracle);
        vm.expectRevert("unauthorized");
        registry.updateRights(PID, H1, 0, 500);
        vm.expectRevert("unauthorized");
        registry.registerProperty(keccak256("n"), H0, 0, 1);
        vm.stopPrank();

        vm.startPrank(hug);
        vm.expectRevert("unauthorized");
        registry.updateRights(PID, H1, 0, 500);
        vm.expectRevert("unauthorized");
        registry.setTaxArrears(landlord, true);
        vm.stopPrank();
    }

    // ---- Factory ----
    function test_factory_setBrokerOnlyAdmin() public {
        vm.prank(stranger);
        vm.expectRevert("unauthorized");
        factory.setBroker(stranger, true);
        vm.prank(broker);
        vm.expectRevert("unauthorized");
        factory.setBroker(stranger, true);
    }

    function test_factory_revokedBrokerCannotCreate() public {
        vm.prank(admin);
        factory.setBroker(broker, false);
        vm.prank(broker);
        vm.expectRevert("not broker");
        factory.createEscrow(PID, landlord, tenant, DEPOSIT, B, E, DOC);
    }

    // ---- Token ----
    function test_token_mintBurnOnlyBank() public {
        vm.startPrank(stranger);
        vm.expectRevert();
        krw.mint(stranger, 1);
        vm.expectRevert();
        krw.burn(tenant, 1);
        vm.stopPrank();
        vm.prank(tenant);
        vm.expectRevert();
        krw.mint(tenant, 1);
    }

    function test_token_bankCannotBurnWithoutAllowance() public {
        vm.prank(bank);
        vm.expectRevert(); // 은행도 보유자 동의(allowance) 없이 몰수할 수 없다
        krw.burn(tenant, 1);
        vm.prank(tenant);
        krw.approve(bank, 10);
        uint256 before = krw.totalSupply();
        vm.prank(bank);
        krw.burn(tenant, 10);
        assertEq(krw.totalSupply(), before - 10);
    }

    // ---- Escrow ----
    function test_escrow_partyFunctionsRejectOutsiders() public {
        _toActive();
        address[3] memory outsiders = [stranger, broker, civil];
        for (uint256 i; i < outsiders.length; i++) {
            vm.startPrank(outsiders[i]);
            vm.expectRevert("unauthorized");
            escrow.depositReturn();
            vm.expectRevert("unauthorized");
            escrow.confirmMoveOut();
            vm.expectRevert("unauthorized");
            escrow.subrogate();
            vm.expectRevert("unauthorized");
            escrow.assumeLease();
            vm.expectRevert("unauthorized");
            escrow.proposeTermination(E - 1 days);
            vm.expectRevert("unauthorized");
            escrow.proposeRenewal(E + 1 days, 0);
            vm.expectRevert("unauthorized");
            escrow.acceptRenewal();
            vm.expectRevert("unauthorized");
            escrow.acceptTermination();
            vm.expectRevert("unauthorized");
            escrow.proposeLandlordChange(stranger);
            vm.stopPrank();
        }
    }

    function test_escrow_crossRoleRejected() public {
        _toActive();
        // 임차인이 임대인 함수, 임대인이 임차인 함수
        vm.prank(tenant);
        vm.expectRevert("unauthorized");
        escrow.depositReturn();
        vm.prank(landlord);
        vm.expectRevert("unauthorized");
        escrow.confirmMoveOut();
        vm.prank(tenant);
        vm.expectRevert("unauthorized");
        escrow.subrogate();
        vm.prank(landlord);
        vm.expectRevert("unauthorized");
        escrow.subrogate();
        vm.prank(landlord);
        vm.expectRevert("unauthorized");
        escrow.depositFunds(1);
    }

    function test_escrow_oracleInputsRejectOutsiders() public {
        _signBoth();
        address[4] memory outsiders = [stranger, tenant, landlord, registryOracle];
        for (uint256 i; i < outsiders.length; i++) {
            vm.startPrank(outsiders[i]);
            vm.expectRevert("unauthorized");
            escrow.confirmOpposability(uint64(block.timestamp));
            vm.expectRevert("unauthorized");
            escrow.approveGuarantee(bytes32(uint256(1)));
            vm.expectRevert("unauthorized");
            escrow.rejectGuarantee();
            vm.expectRevert("unauthorized");
            escrow.recordMoveOut(uint64(block.timestamp));
            vm.expectRevert("unauthorized");
            escrow.confirmRenewalOpposability(uint64(block.timestamp));
            vm.expectRevert("unauthorized");
            escrow.approveRenewalGuarantee(bytes32(uint256(1)));
            vm.stopPrank();
        }
        // 임차인·임대인·타인은 오라클 입력을 못 넣는다(위에서 확인). 반대로 HUG는 오라클 입력(대항력)을 못 넣는다.
        vm.prank(hug);
        vm.expectRevert("unauthorized");
        escrow.confirmOpposability(uint64(block.timestamp));
        vm.prank(civil);
        vm.expectRevert("unauthorized");
        escrow.approveGuarantee(bytes32(uint256(1)));
    }

    function test_escrow_signRejectsOutsiders() public {
        vm.prank(stranger);
        vm.expectRevert("unauthorized");
        escrow.sign();
        vm.prank(hug);
        vm.expectRevert("unauthorized");
        escrow.sign();
    }

    function test_escrow_depositFundsOnlyTenant() public {
        _signBoth();
        vm.prank(stranger);
        vm.expectRevert("unauthorized");
        escrow.depositFunds(1);
    }

    function test_escrow_cancelFunctionsRestricted() public {
        _signBoth();
        vm.prank(stranger);
        vm.expectRevert("unauthorized");
        escrow.cancelByTenant();
        vm.prank(landlord);
        vm.expectRevert("unauthorized");
        escrow.cancelByTenant();
        vm.prank(stranger);
        vm.expectRevert("unauthorized");
        escrow.cancelByLandlord();
        vm.prank(tenant);
        vm.expectRevert("unauthorized");
        escrow.cancelByLandlord();
    }

    function test_escrow_stateGuards_onTerminalStates() public {
        // 종료 상태(Cancelled)에서는 어떤 함수도 동작하지 않는다
        _signBoth();
        _fund(DOWN);
        _rightsChange(101);
        escrow.refund();
        assertEq(uint8(_state()), uint8(JeonseEscrow.State.Cancelled));

        vm.expectRevert("bad state");
        escrow.refund();
        vm.expectRevert("bad state");
        escrow.release();
        vm.expectRevert("bad state");
        escrow.expire();
        vm.prank(tenant);
        vm.expectRevert("bad state");
        escrow.depositFunds(1);
        vm.prank(tenant);
        vm.expectRevert("bad state");
        escrow.cancelByTenant();
        vm.prank(landlord);
        vm.expectRevert("bad state");
        escrow.cancelByLandlord();
        vm.prank(landlord);
        vm.expectRevert("bad state");
        escrow.depositReturn();
        vm.prank(tenant);
        vm.expectRevert("bad state");
        escrow.confirmMoveOut();
        vm.prank(hug);
        vm.expectRevert("bad state");
        escrow.subrogate();
        vm.prank(hug);
        vm.expectRevert("bad state");
        escrow.approveGuarantee(bytes32(uint256(1)));
        vm.prank(civil);
        vm.expectRevert("bad state");
        escrow.confirmOpposability(uint64(block.timestamp));
        vm.expectRevert("bad state");
        escrow.confirmMoveOutByRecord();
        assertEq(_bal(address(escrow)), 0);
    }
}
