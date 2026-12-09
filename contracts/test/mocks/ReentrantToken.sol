// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {ERC20} from "@openzeppelin/contracts/token/ERC20/ERC20.sol";

interface ITokenHook {
    function onTokenSending() external;
    function onTokenReceived() external;
}

/// @dev ERC-777 스타일 훅을 가진 악성 토큰 목. 전송 전(from)·후(to)에 상대가 컨트랙트면 콜백을 호출한다.
///      재진입 공격이 가능한 가장 불리한 토큰을 가정하기 위한 테스트 전용 컨트랙트.
contract ReentrantToken is ERC20 {
    bool public hooksEnabled = true;

    constructor() ERC20("Reentrant", "RE") {}

    function decimals() public pure override returns (uint8) {
        return 0;
    }

    function mint(address to, uint256 amount) external {
        _mint(to, amount);
    }

    function setHooks(bool on) external {
        hooksEnabled = on;
    }

    function transfer(address to, uint256 v) public override returns (bool) {
        _before(msg.sender);
        bool ok = super.transfer(to, v);
        _after(to);
        return ok;
    }

    function transferFrom(address from, address to, uint256 v) public override returns (bool) {
        _before(from);
        bool ok = super.transferFrom(from, to, v);
        _after(to);
        return ok;
    }

    function _before(address from) internal {
        if (hooksEnabled && from.code.length > 0) {
            try ITokenHook(from).onTokenSending() {} catch {} // 훅을 구현하지 않은 컨트랙트(에스크로 등)는 건너뜀
        }
    }

    function _after(address to) internal {
        if (hooksEnabled && to.code.length > 0) {
            try ITokenHook(to).onTokenReceived() {} catch {}
        }
    }
}
