// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {PropertyRegistry} from "./PropertyRegistry.sol";

/// @notice 컨트랙트별 시간 파라미터(초). 기본값은 설계서와 같다(7일/7일/30일).
///         Sepolia 시연에서는 짧게, 테스트에서는 기본값으로 검증한다.
struct EscrowTiming {
    uint64 signWindow; // 생성 후 양측 서명 기한. 초과 시 expire() 가능 (설계서: 7일)
    uint64 refundGrace; // 잔금일 이후 환불 유예 (설계서: 7일)
    uint64 subrogationGrace; // 만기 이후 대위변제 유예 (설계서: 30일)
}

/// @title JeonseEscrow
/// @notice 계약 1건의 보증금을 보관하고 조건부로 집행한다. (설계서 8.6 + 승인된 보완·확장)
/// @dev 모든 토큰 전송은 상태 변경과 이벤트 뒤, 함수의 마지막에 실행된다(Checks-Effects-Interactions).
contract JeonseEscrow {
    enum State {
        Created,
        Funded,
        Active,
        Closed,
        Expired,
        Cancelled,
        Subrogated
    }
    // 앞의 3개는 설계서 원본 순서. TaxArrears, ReleaseTimeout은 보완으로 추가.
    enum RefundReason {
        RightsChanged,
        NotFunded,
        GuaranteeRejected,
        TaxArrears,
        ReleaseTimeout
    }

    /// 갱신(보증금 증액) 협의·집행 상태
    struct Renewal {
        uint64 newEnd; // 0 = 진행 중인 갱신 없음
        uint256 extra; // 증액분 (0이면 기간만 연장)
        bool landlordOK;
        bool tenantOK;
        bool open; // 양측 합의 후 증액분 예치·조건 확인 단계
        uint256 funded; // 예치된 증액분
        bytes32 snapshot; // 합의 시점 권리 스냅샷
        uint64 opposableAt; // 증액분 대항력 시각
        bool guaranteed; // 증액분 보증 승인
    }

    // ---- 불변 ----
    PropertyRegistry public immutable registry;
    IERC20 public immutable krw;
    address public immutable hug;
    address public immutable civilOracle;
    bytes32 public immutable propertyId;
    address public immutable tenant;
    uint64 public immutable createdAt;
    uint64 public immutable balanceDate;
    bytes32 public immutable docHash; // 계약서 PDF 해시
    bytes32 public immutable rightsSnapshot; // 계약 시점 권리관계
    uint64 public immutable signWindow;
    uint64 public immutable refundGrace;
    uint64 public immutable subrogationGrace;

    // ---- 가변 (확장 함수로만 변경) ----
    address public landlord;
    uint256 public deposit;
    uint64 public endDate;

    uint256 public funded;
    uint64 public opposableAt; // 대항력 발생 시각(0 = 미발생)
    bool public landlordSigned;
    bool public tenantSigned;
    bool public guaranteed;
    bool public guaranteeRejected;
    bool public returnDeposited;
    State public state;

    // 확장 상태
    address public pendingLandlord; // assumeLease 대기 중인 새 소유자
    uint64 public moveOutAt; // 주민센터 오라클의 전출 기록(0 = 없음)
    uint64 public terminationEnd; // mutualTerminate 제안 만기(0 = 없음)
    bool public terminationLandlordOK;
    bool public terminationTenantOK;
    Renewal public renewal;

    // ---- 이벤트 (원본) ----
    event Signed(address indexed party);
    event Deposited(address indexed from, uint256 amount, uint256 total);
    event OpposabilityConfirmed(uint64 effectiveAt);
    event GuaranteeApproved(bytes32 certHash);
    event Released(address indexed landlord, uint256 amount);
    event Refunded(address indexed tenant, uint256 amount, RefundReason reason);
    event ReturnDeposited(uint256 amount);
    event Closed(uint256 amount);
    event Subrogated(address indexed hug, uint256 amount);
    // ---- 이벤트 (보완: 인덱서가 모든 상태 전이를 볼 수 있도록) ----
    event Expired();
    event GuaranteeRejected();
    // ---- 이벤트 (확장) ----
    event ContractCancelled(address indexed by, uint256 toLandlord, uint256 toTenant);
    event LandlordChangeProposed(address indexed newLandlord);
    event LeaseAssumed(address indexed oldLandlord, address indexed newLandlord);
    event MoveOutRecorded(uint64 at);
    event TerminationProposed(address indexed by, uint64 newEnd);
    event EndDateChanged(uint64 oldEnd, uint64 newEnd);
    event RenewalProposed(address indexed by, uint64 newEnd, uint256 extra);
    event RenewalOpened(uint64 newEnd, uint256 extra, bytes32 snapshot);
    event RenewalDeposited(address indexed from, uint256 amount, uint256 total);
    event RenewalOpposabilityConfirmed(uint64 effectiveAt);
    event RenewalGuaranteeApproved(bytes32 certHash);
    event RenewalReleased(uint64 newEnd, uint256 extra, uint256 newDeposit);
    event RenewalCancelled(uint256 refunded);

    modifier only(address who) {
        require(msg.sender == who, "unauthorized");
        _;
    }
    modifier inState(State s) {
        require(state == s, "bad state");
        _;
    }

    constructor(
        PropertyRegistry _r,
        IERC20 _krw,
        address _hug,
        address _civil,
        bytes32 _id,
        address _landlord,
        address _tenant,
        uint256 _deposit,
        uint64 _balanceDate,
        uint64 _endDate,
        bytes32 _docHash,
        EscrowTiming memory t
    ) {
        require(address(_r) != address(0) && address(_krw) != address(0), "zero address");
        require(_hug != address(0) && _civil != address(0), "zero address");
        require(_landlord != address(0) && _tenant != address(0), "zero address");
        require(_landlord != _tenant, "same party");
        require(_deposit > 0, "deposit zero");
        require(_balanceDate < _endDate, "bad dates");
        require(t.signWindow > 0 && t.refundGrace > 0 && t.subrogationGrace > 0, "bad timing");

        registry = _r;
        krw = _krw;
        hug = _hug;
        civilOracle = _civil;
        propertyId = _id;
        landlord = _landlord;
        tenant = _tenant;
        deposit = _deposit;
        balanceDate = _balanceDate;
        endDate = _endDate;
        docHash = _docHash;
        createdAt = uint64(block.timestamp);
        signWindow = t.signWindow;
        refundGrace = t.refundGrace;
        subrogationGrace = t.subrogationGrace;
        (bytes32 h,,, bool eligible, bool exists) = _r.props(_id);
        require(exists && eligible, "not eligible");
        rightsSnapshot = h;
        state = State.Created;
    }

    // ------------------------------------------------------------------ 계약 체결
    function sign() external inState(State.Created) {
        if (msg.sender == landlord) landlordSigned = true;
        else if (msg.sender == tenant) tenantSigned = true;
        else revert("unauthorized");
        emit Signed(msg.sender);
    }

    function expire() external inState(State.Created) {
        require(!(landlordSigned && tenantSigned), "signed");
        require(block.timestamp > createdAt + signWindow, "too early");
        state = State.Expired; // 서명 전에는 예치금이 없다
        emit Expired();
    }

    function depositFunds(uint256 v) external only(tenant) inState(State.Created) {
        require(landlordSigned && tenantSigned, "not signed");
        require(v > 0, "zero amount");
        require(funded + v <= deposit, "over deposit");
        funded += v; // Effects
        if (funded == deposit) state = State.Funded;
        emit Deposited(msg.sender, v, funded);
        require(krw.transferFrom(msg.sender, address(this), v), "transfer failed"); // Interaction (msg.sender == tenant)
    }

    // ------------------------------------------------------------------ 기관 입력
    function confirmOpposability(uint64 effectiveAt) external only(civilOracle) {
        require(state == State.Created || state == State.Funded, "bad state");
        require(effectiveAt != 0, "zero time");
        opposableAt = effectiveAt; // 지급 전에는 정정 가능
        emit OpposabilityConfirmed(effectiveAt);
    }

    function approveGuarantee(bytes32 certHash) external only(hug) {
        require(state == State.Created || state == State.Funded, "bad state");
        require(!guaranteeRejected && !guaranteed, "decided");
        guaranteed = true;
        emit GuaranteeApproved(certHash);
    }

    function rejectGuarantee() external only(hug) {
        require(state == State.Created || state == State.Funded, "bad state");
        require(!guaranteeRejected && !guaranteed, "decided");
        guaranteeRejected = true;
        emit GuaranteeRejected();
    }

    // ------------------------------------------------------------------ 지급 / 환불
    function release() external inState(State.Funded) {
        require(registry.isFresh(), "oracle stale");
        (bytes32 h,,,,) = registry.props(propertyId);
        require(h == rightsSnapshot, "rights changed");
        require(!registry.taxArrears(landlord), "tax arrears");
        require(guaranteed, "no guarantee");
        require(opposableAt != 0 && block.timestamp >= opposableAt, "not opposable");
        state = State.Active;
        emit Released(landlord, deposit);
        require(krw.transfer(landlord, deposit), "transfer failed");
    }

    function refund() external {
        require(state == State.Created || state == State.Funded, "bad state");
        RefundReason reason = _refundReason(); // 조건이 없으면 revert

        uint256 amt = funded;
        funded = 0;
        state = State.Cancelled;
        emit Refunded(tenant, amt, reason);
        if (amt > 0) require(krw.transfer(tenant, amt), "transfer failed");
    }

    /// @dev 환불 사유를 우선순위대로 판정한다. 모든 경로가 명시적으로 반환하거나 revert한다(기본값 오용 방지).
    function _refundReason() internal view returns (RefundReason) {
        (bytes32 h,,,,) = registry.props(propertyId);
        if (h != rightsSnapshot) return RefundReason.RightsChanged;
        if (guaranteeRejected) return RefundReason.GuaranteeRejected;
        if (registry.taxArrears(landlord)) return RefundReason.TaxArrears;
        if (block.timestamp > balanceDate + refundGrace) {
            return state == State.Created ? RefundReason.NotFunded : RefundReason.ReleaseTimeout;
        }
        revert("no refund condition");
    }

    // ------------------------------------------------------------------ 만기
    function depositReturn() external only(landlord) inState(State.Active) {
        require(!returnDeposited, "already");
        returnDeposited = true;
        emit ReturnDeposited(deposit);
        require(krw.transferFrom(msg.sender, address(this), deposit), "transfer failed"); // msg.sender == landlord
    }

    function confirmMoveOut() external only(tenant) inState(State.Active) {
        _close();
    }

    /// @notice (확장) 임차인이 확인하지 않아도 주민센터 전출 기록이 있으면 누구나 종료 처리
    function confirmMoveOutByRecord() external inState(State.Active) {
        require(moveOutAt != 0, "no move-out record");
        _close();
    }

    function recordMoveOut(uint64 at) external only(civilOracle) inState(State.Active) {
        require(at != 0 && at <= block.timestamp, "bad time");
        moveOutAt = at;
        emit MoveOutRecorded(at);
    }

    function _close() internal {
        require(returnDeposited, "not deposited");
        uint256 amt = deposit + renewal.funded; // 미결 갱신 예치분은 함께 돌려준다
        delete renewal;
        state = State.Closed;
        emit Closed(deposit);
        require(krw.transfer(tenant, amt), "transfer failed");
    }

    function subrogate() external only(hug) inState(State.Active) {
        require(!returnDeposited && block.timestamp > endDate + subrogationGrace, "not due");
        uint256 rf = renewal.funded;
        delete renewal;
        state = State.Subrogated; // HUG는 임대인에 대한 구상채권 취득
        emit Subrogated(hug, deposit);
        require(krw.transferFrom(msg.sender, tenant, deposit), "transfer failed"); // msg.sender == hug
        if (rf > 0) require(krw.transfer(tenant, rf), "transfer failed");
    }

    // ------------------------------------------------------------------ 확장 1·2: 계약금 해제 (민법 565 취지)
    /// @notice 임차인 해제: 이행 착수(잔금일) 전에 계약금을 포기하고 해제한다. 계약금은 임대인에게 간다.
    function cancelByTenant() external only(tenant) inState(State.Created) {
        require(landlordSigned && tenantSigned, "not signed");
        require(block.timestamp < balanceDate, "performance begun");
        uint256 amt = funded;
        funded = 0;
        state = State.Cancelled;
        emit ContractCancelled(msg.sender, amt, 0);
        if (amt > 0) require(krw.transfer(landlord, amt), "transfer failed");
    }

    /// @notice 임대인 해제: 같은 금액을 더해 배액을 임차인에게 지급해야 한다(임대인의 allowance 필요).
    function cancelByLandlord() external only(landlord) inState(State.Created) {
        require(landlordSigned && tenantSigned, "not signed");
        require(block.timestamp < balanceDate, "performance begun");
        uint256 amt = funded;
        funded = 0;
        state = State.Cancelled;
        emit ContractCancelled(msg.sender, 0, amt * 2);
        if (amt > 0) {
            require(krw.transferFrom(msg.sender, tenant, amt), "transfer failed"); // 임대인이 추가하는 배액분
            require(krw.transfer(tenant, amt), "transfer failed"); // 예치된 계약금 반환
        }
    }

    // ------------------------------------------------------------------ 확장 3: 임대인 지위 승계
    /// @notice 등기소 오라클이 소유권 이전을 확인하고 새 소유자를 지정한다(대항력 있는 임차인에 한함).
    function proposeLandlordChange(address newLandlord) external inState(State.Active) {
        require(msg.sender == registry.registryOracle(), "unauthorized");
        require(!returnDeposited, "return deposited");
        require(opposableAt != 0 && block.timestamp >= opposableAt, "not opposable");
        require(newLandlord != address(0) && newLandlord != landlord && newLandlord != tenant, "bad landlord");
        pendingLandlord = newLandlord;
        emit LandlordChangeProposed(newLandlord);
    }

    /// @notice 새 소유자가 직접 서명(호출)해 임대인 지위를 승계한다.
    function assumeLease() external inState(State.Active) {
        require(pendingLandlord != address(0) && msg.sender == pendingLandlord, "unauthorized");
        require(!returnDeposited, "return deposited");
        address old = landlord;
        landlord = msg.sender;
        pendingLandlord = address(0);
        emit LeaseAssumed(old, msg.sender);
    }

    // ------------------------------------------------------------------ 확장 4: 합의 중도 해지 (만기 앞당김)
    function proposeTermination(uint64 newEnd) external inState(State.Active) {
        require(msg.sender == landlord || msg.sender == tenant, "unauthorized");
        require(!returnDeposited, "return deposited");
        require(newEnd != 0 && newEnd < endDate, "bad end");
        terminationEnd = newEnd;
        terminationLandlordOK = msg.sender == landlord;
        terminationTenantOK = msg.sender == tenant;
        emit TerminationProposed(msg.sender, newEnd);
    }

    function acceptTermination() external inState(State.Active) {
        require(msg.sender == landlord || msg.sender == tenant, "unauthorized");
        require(terminationEnd != 0 && terminationEnd < endDate, "no proposal");
        if (msg.sender == landlord) terminationLandlordOK = true;
        else terminationTenantOK = true;
        if (terminationLandlordOK && terminationTenantOK) {
            uint64 old = endDate;
            endDate = terminationEnd;
            terminationEnd = 0;
            terminationLandlordOK = false;
            terminationTenantOK = false;
            emit EndDateChanged(old, endDate);
        }
    }

    // ------------------------------------------------------------------ 확장 5: 갱신·증액
    function proposeRenewal(uint64 newEnd, uint256 extra) external inState(State.Active) {
        require(msg.sender == landlord || msg.sender == tenant, "unauthorized");
        require(!returnDeposited, "return deposited");
        require(renewal.newEnd == 0, "renewal pending");
        require(newEnd > endDate, "bad end");
        renewal.newEnd = newEnd;
        renewal.extra = extra;
        renewal.landlordOK = msg.sender == landlord;
        renewal.tenantOK = msg.sender == tenant;
        emit RenewalProposed(msg.sender, newEnd, extra);
    }

    function acceptRenewal() external inState(State.Active) {
        require(msg.sender == landlord || msg.sender == tenant, "unauthorized");
        require(!returnDeposited, "return deposited");
        require(renewal.newEnd != 0 && !renewal.open, "no proposal");
        require(renewal.newEnd > endDate, "bad end");
        if (msg.sender == landlord) renewal.landlordOK = true;
        else renewal.tenantOK = true;
        if (!(renewal.landlordOK && renewal.tenantOK)) return;

        if (renewal.extra == 0) {
            // 증액 없는 기간 연장은 즉시 반영
            uint64 old = endDate;
            endDate = renewal.newEnd;
            delete renewal;
            emit EndDateChanged(old, endDate);
        } else {
            // 증액분은 새 스냅샷 기준으로 같은 release 조건을 다시 거친다
            (bytes32 h,,,,) = registry.props(propertyId);
            renewal.open = true;
            renewal.snapshot = h;
            emit RenewalOpened(renewal.newEnd, renewal.extra, h);
        }
    }

    function depositRenewalFunds(uint256 v) external only(tenant) inState(State.Active) {
        require(renewal.open && !returnDeposited, "not open");
        require(v > 0, "zero amount");
        require(renewal.funded + v <= renewal.extra, "over extra");
        renewal.funded += v;
        emit RenewalDeposited(msg.sender, v, renewal.funded);
        require(krw.transferFrom(msg.sender, address(this), v), "transfer failed"); // msg.sender == tenant
    }

    function confirmRenewalOpposability(uint64 effectiveAt) external only(civilOracle) inState(State.Active) {
        require(renewal.open && effectiveAt != 0, "not open");
        renewal.opposableAt = effectiveAt;
        emit RenewalOpposabilityConfirmed(effectiveAt);
    }

    function approveRenewalGuarantee(bytes32 certHash) external only(hug) inState(State.Active) {
        require(renewal.open, "not open");
        renewal.guaranteed = true;
        emit RenewalGuaranteeApproved(certHash);
    }

    function releaseRenewal() external inState(State.Active) {
        require(renewal.open && !returnDeposited, "not open");
        require(renewal.funded == renewal.extra, "not funded");
        require(registry.isFresh(), "oracle stale");
        (bytes32 h,,,,) = registry.props(propertyId);
        require(h == renewal.snapshot, "rights changed");
        require(!registry.taxArrears(landlord), "tax arrears");
        require(renewal.guaranteed, "no guarantee");
        require(renewal.opposableAt != 0 && block.timestamp >= renewal.opposableAt, "not opposable");

        uint256 amt = renewal.extra;
        endDate = renewal.newEnd;
        deposit += amt;
        uint64 newEnd = renewal.newEnd;
        delete renewal;
        emit RenewalReleased(newEnd, amt, deposit);
        require(krw.transfer(landlord, amt), "transfer failed");
    }

    /// @notice 갱신 취소. 임차인은 언제든, 임대인은 예치 전에만, 누구나 권리 변동·체납 발생 시.
    function cancelRenewal() external inState(State.Active) {
        require(renewal.newEnd != 0, "no proposal");
        bool broken = false;
        if (renewal.open) {
            (bytes32 h,,,,) = registry.props(propertyId);
            broken = h != renewal.snapshot || registry.taxArrears(landlord);
        }
        require(
            msg.sender == tenant || (msg.sender == landlord && renewal.funded == 0) || broken, "unauthorized"
        );
        uint256 amt = renewal.funded;
        delete renewal;
        emit RenewalCancelled(amt);
        if (amt > 0) require(krw.transfer(tenant, amt), "transfer failed");
    }

    // ------------------------------------------------------------------ 조회
    function isFinished() external view returns (bool) {
        return state == State.Closed || state == State.Expired || state == State.Cancelled
            || state == State.Subrogated;
    }
}
