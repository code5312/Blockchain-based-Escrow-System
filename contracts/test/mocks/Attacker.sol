// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {ITokenHook} from "./ReentrantToken.sol";

/// @dev 임차인/임대인 역할을 맡는 악성 컨트랙트. 토큰 훅이 불릴 때 미리 정해 둔 호출들을 재진입으로 시도한다.
contract Attacker is ITokenHook {
    struct Call {
        address target;
        bytes data;
    }

    Call[] internal onSend;
    Call[] internal onReceive;
    bool internal busy;
    uint256 public attempts;
    uint256 public successes;
    bytes[] public failures;

    function queueOnSend(address target, bytes calldata data) external {
        onSend.push(Call(target, data));
    }

    function queueOnReceive(address target, bytes calldata data) external {
        onReceive.push(Call(target, data));
    }

    function clear() external {
        delete onSend;
        delete onReceive;
    }

    /// 이 컨트랙트가 직접 호출자로 나서도록 하는 중계(일반 행위용)
    function exec(address target, bytes calldata data) external returns (bytes memory) {
        (bool ok, bytes memory ret) = target.call(data);
        if (!ok) {
            assembly {
                revert(add(ret, 32), mload(ret))
            }
        }
        return ret;
    }

    function onTokenSending() external override {
        _run(onSend);
    }

    function onTokenReceived() external override {
        _run(onReceive);
    }

    function _run(Call[] storage calls) internal {
        if (busy) return; // 재귀 폭주 방지: 첫 진입에서만 공격
        busy = true;
        for (uint256 i; i < calls.length; i++) {
            attempts++;
            (bool ok, bytes memory ret) = calls[i].target.call(calls[i].data);
            if (ok) successes++;
            else failures.push(ret);
        }
        busy = false;
    }

    function failureCount() external view returns (uint256) {
        return failures.length;
    }
}
