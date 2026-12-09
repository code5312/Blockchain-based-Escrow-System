// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {EIP712} from "@openzeppelin/contracts/utils/cryptography/EIP712.sol";
import {ECDSA} from "@openzeppelin/contracts/utils/cryptography/ECDSA.sol";

/// @title PropertyRegistry
/// @notice 기관 오라클이 갱신하는 매물별 권리 상태. 설계서 8.6 + 8.5(EIP-712 서명 진입점).
/// @dev 오라클은 (a) 직접 트랜잭션 또는 (b) EIP-712 서명 메시지를 누구나 제출하는 방식 중 하나로 기록할 수 있다.
///      (b)는 서명자가 곧 기록 주체이며 receiptNo(등기)·nonce(국세청)가 단조 증가해야 반영된다.
contract PropertyRegistry is EIP712 {
    struct Property {
        bytes32 rightsHash;
        uint256 seniorDebt;
        uint64 lastReceiptNo;
        bool eligible; // HUG 보증 가능 여부
        bool exists;
    }

    // ---- EIP-712 타입 ----
    bytes32 public constant REGISTRATION_TYPEHASH =
        keccak256("PropertyRegistration(bytes32 propertyId,bytes32 rightsHash,uint256 seniorDebt,uint64 receiptNo)");
    bytes32 public constant RIGHTS_UPDATE_TYPEHASH =
        keccak256("RightsUpdate(bytes32 propertyId,bytes32 rightsHash,uint256 seniorDebt,uint64 receiptNo)");
    bytes32 public constant TAX_UPDATE_TYPEHASH = keccak256("TaxUpdate(address landlord,bool arrears,uint64 nonce)");

    address public immutable registryOracle; // 등기소
    address public immutable taxOracle; // 국세청
    address public immutable hug; // 보증기관
    uint64 public immutable heartbeatTtl; // 생존 신호 유효 시간(초). 설계서 기본 600

    mapping(bytes32 => Property) public props;
    mapping(address => bool) public taxArrears;
    mapping(address => uint64) public lastBeat; // 오라클별 마지막 생존 신호
    uint64 public lastTaxNonce; // 국세청 서명 메시지 nonce(단조 증가)

    event PropertyRegistered(bytes32 indexed id, bytes32 rightsHash, uint256 seniorDebt);
    event RightsChanged(bytes32 indexed id, bytes32 oldHash, bytes32 newHash, uint64 receiptNo);
    event TaxArrearsSet(address indexed landlord, bool flag);
    event EligibilitySet(bytes32 indexed id, bool ok);
    event Heartbeat(address indexed oracle, uint64 at);

    modifier only(address who) {
        require(msg.sender == who, "unauthorized");
        _;
    }

    constructor(address _registry, address _tax, address _hug, uint64 _heartbeatTtl) EIP712("SafeJeonse", "1") {
        require(_registry != address(0) && _tax != address(0) && _hug != address(0), "zero address");
        require(_heartbeatTtl > 0, "ttl zero");
        registryOracle = _registry;
        taxOracle = _tax;
        hug = _hug;
        heartbeatTtl = _heartbeatTtl;
    }

    // ------------------------------------------------------------------ 등기소
    function registerProperty(bytes32 id, bytes32 h, uint256 debt, uint64 receiptNo) external only(registryOracle) {
        _register(id, h, debt, receiptNo);
    }

    function registerPropertyBySig(bytes32 id, bytes32 h, uint256 debt, uint64 receiptNo, bytes calldata sig) external {
        bytes32 digest = _hashTypedDataV4(keccak256(abi.encode(REGISTRATION_TYPEHASH, id, h, debt, receiptNo)));
        require(ECDSA.recover(digest, sig) == registryOracle, "bad signature");
        _register(id, h, debt, receiptNo);
    }

    function updateRights(bytes32 id, bytes32 h, uint256 debt, uint64 receiptNo) external only(registryOracle) {
        _update(id, h, debt, receiptNo);
    }

    function updateRightsBySig(bytes32 id, bytes32 h, uint256 debt, uint64 receiptNo, bytes calldata sig) external {
        bytes32 digest = _hashTypedDataV4(keccak256(abi.encode(RIGHTS_UPDATE_TYPEHASH, id, h, debt, receiptNo)));
        require(ECDSA.recover(digest, sig) == registryOracle, "bad signature");
        _update(id, h, debt, receiptNo);
    }

    function _register(bytes32 id, bytes32 h, uint256 debt, uint64 receiptNo) internal {
        require(!props[id].exists, "exists");
        props[id] = Property(h, debt, receiptNo, false, true);
        emit PropertyRegistered(id, h, debt);
    }

    function _update(bytes32 id, bytes32 h, uint256 debt, uint64 receiptNo) internal {
        Property storage p = props[id];
        require(p.exists && receiptNo > p.lastReceiptNo, "stale"); // 순서·멱등성 보장
        emit RightsChanged(id, p.rightsHash, h, receiptNo);
        p.rightsHash = h;
        p.seniorDebt = debt;
        p.lastReceiptNo = receiptNo;
    }

    // ------------------------------------------------------------------ 국세청
    function setTaxArrears(address landlord, bool flag) external only(taxOracle) {
        _setTax(landlord, flag);
    }

    function setTaxArrearsBySig(address landlord, bool flag, uint64 nonce, bytes calldata sig) external {
        bytes32 digest = _hashTypedDataV4(keccak256(abi.encode(TAX_UPDATE_TYPEHASH, landlord, flag, nonce)));
        require(ECDSA.recover(digest, sig) == taxOracle, "bad signature");
        require(nonce > lastTaxNonce, "stale");
        lastTaxNonce = nonce;
        _setTax(landlord, flag);
    }

    function _setTax(address landlord, bool flag) internal {
        taxArrears[landlord] = flag;
        emit TaxArrearsSet(landlord, flag);
    }

    // ------------------------------------------------------------------ HUG
    /// @dev 등록된 매물에만 설정할 수 있다(등록 전 설정 후 덮어쓰기 문제 방지).
    function setEligibility(bytes32 id, bool ok) external only(hug) {
        require(props[id].exists, "no property");
        props[id].eligible = ok;
        emit EligibilitySet(id, ok);
    }

    // ------------------------------------------------------------------ 생존 신호
    /// @dev 서명 대리 제출은 허용하지 않는다. 재생(replay)된 오래된 신호로 생존을 위장할 수 없어야 한다.
    function heartbeat() external {
        require(msg.sender == registryOracle || msg.sender == taxOracle, "unauthorized");
        lastBeat[msg.sender] = uint64(block.timestamp);
        emit Heartbeat(msg.sender, uint64(block.timestamp));
    }

    /// @notice 등기소·국세청 오라클이 모두 TTL 안에 생존 신호를 보냈는가
    /// @dev 0 == '한 번도 신호를 보내지 않음' 센티널 비교라 strict equality 경고는 의도된 사용이다.
    // slither-disable-next-line incorrect-equality
    function isFresh() external view returns (bool) {
        uint64 a = lastBeat[registryOracle];
        uint64 b = lastBeat[taxOracle];
        if (a == 0 || b == 0) return false; // 0 = 생존 신호를 한 번도 보내지 않음(센티널)
        return block.timestamp - a <= heartbeatTtl && block.timestamp - b <= heartbeatTtl;
    }

    /// @notice EIP-712 도메인 구분자(어댑터·검증 도구용)
    function domainSeparator() external view returns (bytes32) {
        return _domainSeparatorV4();
    }
}
