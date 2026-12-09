// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {PropertyRegistry} from "./PropertyRegistry.sol";
import {JeonseEscrow, EscrowTiming} from "./JeonseEscrow.sol";

/// @title EscrowFactory
/// @notice 등록 중개사만 에스크로를 만들 수 있고, 매물당 진행 중 계약은 하나.
contract EscrowFactory {
    PropertyRegistry public immutable registry;
    IERC20 public immutable krw;
    address public immutable hug;
    address public immutable civilOracle;
    address public immutable admin; // 컨소시엄 다중서명 지갑(데모: 단일 EOA)
    uint64 public immutable signWindow;
    uint64 public immutable refundGrace;
    uint64 public immutable subrogationGrace;

    mapping(address => bool) public brokers;
    mapping(bytes32 => address) public activeEscrow;
    mapping(address => bool) public isEscrow; // 앱은 여기 등록된 에스크로만 신뢰

    event BrokerSet(address indexed broker, bool ok);
    event EscrowCreated(bytes32 indexed id, address escrow, address landlord, address tenant, uint256 deposit);

    constructor(
        PropertyRegistry _r,
        IERC20 _krw,
        address _hug,
        address _civil,
        address _admin,
        EscrowTiming memory t
    ) {
        require(address(_r) != address(0) && address(_krw) != address(0), "zero address");
        require(_hug != address(0) && _civil != address(0) && _admin != address(0), "zero address");
        require(t.signWindow > 0 && t.refundGrace > 0 && t.subrogationGrace > 0, "bad timing");
        registry = _r;
        krw = _krw;
        hug = _hug;
        civilOracle = _civil;
        admin = _admin;
        signWindow = t.signWindow;
        refundGrace = t.refundGrace;
        subrogationGrace = t.subrogationGrace;
    }

    function setBroker(address b, bool ok) external {
        require(msg.sender == admin, "unauthorized");
        brokers[b] = ok;
        emit BrokerSet(b, ok);
    }

    function createEscrow(
        bytes32 id,
        address landlord,
        address tenant,
        uint256 deposit,
        uint64 balanceDate,
        uint64 endDate,
        bytes32 docHash
    ) external returns (address) {
        require(brokers[msg.sender], "not broker");
        (,,, bool eligible, bool exists) = registry.props(id);
        require(exists && eligible, "not eligible");
        require(!registry.taxArrears(landlord), "tax arrears");
        address cur = activeEscrow[id];
        require(cur == address(0) || JeonseEscrow(cur).isFinished(), "active contract exists");

        JeonseEscrow e = new JeonseEscrow(
            registry,
            krw,
            hug,
            civilOracle,
            id,
            landlord,
            tenant,
            deposit,
            balanceDate,
            endDate,
            docHash,
            EscrowTiming(signWindow, refundGrace, subrogationGrace)
        );
        activeEscrow[id] = address(e);
        isEscrow[address(e)] = true;
        emit EscrowCreated(id, address(e), landlord, tenant, deposit);
        return address(e);
    }
}
