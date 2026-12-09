// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {ERC20} from "@openzeppelin/contracts/token/ERC20/ERC20.sol";

/// @title KRWDepositToken
/// @notice 1토큰 = 1원인 ERC-20 예금토큰(데모). 에스크로 은행만 mint/burn 할 수 있다.
/// @dev decimals = 0. 실제 예금 담보 발행은 은행 코어뱅킹(오프체인)의 몫이다.
contract KRWDepositToken is ERC20 {
    address public immutable bank;

    error NotBank();

    modifier onlyBank() {
        if (msg.sender != bank) revert NotBank();
        _;
    }

    constructor(address _bank) ERC20("KRW Deposit Token (DEMO)", "dKRW") {
        require(_bank != address(0), "bank zero");
        bank = _bank;
    }

    function decimals() public pure override returns (uint8) {
        return 0;
    }

    /// @notice 예금 입금에 대응해 토큰 발행
    function mint(address to, uint256 amount) external onlyBank {
        _mint(to, amount);
    }

    /// @notice 토큰 상환(원화 출금)에 대응해 소각.
    /// @dev 은행이 임의 주소의 토큰을 몰수하지 못하도록, 자기 잔액이 아니면 보유자의 allowance가 필요하다.
    function burn(address from, uint256 amount) external onlyBank {
        if (from != msg.sender) _spendAllowance(from, msg.sender, amount);
        _burn(from, amount);
    }
}
