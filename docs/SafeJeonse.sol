// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

interface IERC20 {
    function transfer(address to, uint256 v) external returns (bool);
    function transferFrom(address from, address to, uint256 v) external returns (bool);
}

contract PropertyRegistry {
    struct Property {
        bytes32 rightsHash;
        uint256 seniorDebt;
        uint64  lastReceiptNo;
        bool    eligible;
        bool    exists;
    }

    address public immutable registryOracle;
    address public immutable taxOracle;
    address public immutable hug;
    mapping(bytes32 => Property) public props;
    mapping(address => bool) public taxArrears;
    mapping(address => uint64) public lastBeat;

    event PropertyRegistered(bytes32 indexed id, bytes32 rightsHash, uint256 seniorDebt);
    event RightsChanged(bytes32 indexed id, bytes32 oldHash, bytes32 newHash, uint64 receiptNo);
    event TaxArrearsSet(address indexed landlord, bool flag);
    event Heartbeat(address indexed oracle, uint64 at);

    modifier only(address who) { require(msg.sender == who, "unauthorized"); _; }

    constructor(address _registry, address _tax, address _hug) {
        registryOracle = _registry; taxOracle = _tax; hug = _hug;
    }

    function registerProperty(bytes32 id, bytes32 h, uint256 debt, uint64 receiptNo)
        external only(registryOracle)
    {
        require(!props[id].exists, "exists");
        props[id] = Property(h, debt, receiptNo, false, true);
        emit PropertyRegistered(id, h, debt);
    }

    function updateRights(bytes32 id, bytes32 h, uint256 debt, uint64 receiptNo)
        external only(registryOracle)
    {
        Property storage p = props[id];
        require(p.exists && receiptNo > p.lastReceiptNo, "stale");
        emit RightsChanged(id, p.rightsHash, h, receiptNo);
        p.rightsHash = h; p.seniorDebt = debt; p.lastReceiptNo = receiptNo;
    }

    function setTaxArrears(address landlord, bool flag) external only(taxOracle) {
        taxArrears[landlord] = flag;
        emit TaxArrearsSet(landlord, flag);
    }

    function setEligibility(bytes32 id, bool ok) external only(hug) {
        props[id].eligible = ok;
    }

    function heartbeat() external {
        require(msg.sender == registryOracle || msg.sender == taxOracle, "unauthorized");
        lastBeat[msg.sender] = uint64(block.timestamp);
        emit Heartbeat(msg.sender, uint64(block.timestamp));
    }

    function isFresh() external view returns (bool) {
        return block.timestamp - lastBeat[registryOracle] <= 10 minutes
            && block.timestamp - lastBeat[taxOracle] <= 10 minutes;
    }
}

contract EscrowFactory {
    PropertyRegistry public immutable registry;
    IERC20 public immutable krw;
    address public immutable hug;
    address public immutable civilOracle;
    address public immutable admin;
    mapping(address => bool) public brokers;
    mapping(bytes32 => address) public activeEscrow;
    mapping(address => bool) public isEscrow;

    event EscrowCreated(bytes32 indexed id, address escrow, address landlord,
                        address tenant, uint256 deposit);

    constructor(PropertyRegistry _r, IERC20 _krw, address _hug, address _civil, address _admin) {
        registry = _r; krw = _krw; hug = _hug; civilOracle = _civil; admin = _admin;
    }

    function setBroker(address b, bool ok) external {
        require(msg.sender == admin, "unauthorized");
        brokers[b] = ok;
    }

    function createEscrow(bytes32 id, address landlord, address tenant, uint256 deposit,
                          uint64 balanceDate, uint64 endDate, bytes32 docHash)
        external returns (address)
    {
        require(brokers[msg.sender], "not broker");
        (, , , bool eligible, bool exists) = registry.props(id);
        require(exists && eligible, "not eligible");
        require(!registry.taxArrears(landlord), "tax arrears");
        address cur = activeEscrow[id];
        require(cur == address(0) || JeonseEscrow(cur).isFinished(), "active contract exists");

        JeonseEscrow e = new JeonseEscrow(registry, krw, hug, civilOracle, id,
                                          landlord, tenant, deposit, balanceDate, endDate, docHash);
        activeEscrow[id] = address(e);
        isEscrow[address(e)] = true;
        emit EscrowCreated(id, address(e), landlord, tenant, deposit);
        return address(e);
    }
}

contract JeonseEscrow {
    enum State { Created, Funded, Active, Closed, Expired, Cancelled, Subrogated }
    enum RefundReason { RightsChanged, NotFunded, GuaranteeRejected }

    PropertyRegistry public immutable registry;
    IERC20  public immutable krw;
    address public immutable hug;
    address public immutable civilOracle;
    bytes32 public immutable propertyId;
    address public immutable landlord;
    address public immutable tenant;
    uint256 public immutable deposit;
    uint64  public immutable createdAt;
    uint64  public immutable balanceDate;
    uint64  public immutable endDate;
    bytes32 public immutable docHash;
    bytes32 public immutable rightsSnapshot;

    uint256 public funded;
    uint64  public opposableAt;
    bool public landlordSigned;
    bool public tenantSigned;
    bool public guaranteed;
    bool public guaranteeRejected;
    bool public returnDeposited;
    State public state;

    event Signed(address indexed party);
    event Deposited(address indexed from, uint256 amount, uint256 total);
    event OpposabilityConfirmed(uint64 effectiveAt);
    event GuaranteeApproved(bytes32 certHash);
    event Released(address indexed landlord, uint256 amount);
    event Refunded(address indexed tenant, uint256 amount, RefundReason reason);
    event ReturnDeposited(uint256 amount);
    event Closed(uint256 amount);
    event Subrogated(address indexed hug, uint256 amount);

    modifier only(address who) { require(msg.sender == who, "unauthorized"); _; }
    modifier inState(State s) { require(state == s, "bad state"); _; }

    constructor(PropertyRegistry _r, IERC20 _krw, address _hug, address _civil, bytes32 _id,
                address _landlord, address _tenant, uint256 _deposit,
                uint64 _balanceDate, uint64 _endDate, bytes32 _docHash) {
        registry = _r; krw = _krw; hug = _hug; civilOracle = _civil; propertyId = _id;
        landlord = _landlord; tenant = _tenant; deposit = _deposit;
        balanceDate = _balanceDate; endDate = _endDate; docHash = _docHash;
        createdAt = uint64(block.timestamp);
        (bytes32 h, , , , ) = _r.props(_id);
        rightsSnapshot = h;
        state = State.Created;
    }

    function sign() external inState(State.Created) {
        if (msg.sender == landlord) landlordSigned = true;
        else if (msg.sender == tenant) tenantSigned = true;
        else revert("unauthorized");
        emit Signed(msg.sender);
    }

    function expire() external inState(State.Created) {
        require(!(landlordSigned && tenantSigned), "signed");
        require(block.timestamp > createdAt + 7 days, "too early");
        state = State.Expired;
    }

    function depositFunds(uint256 v) external only(tenant) inState(State.Created) {
        require(landlordSigned && tenantSigned, "not signed");
        require(funded + v <= deposit, "over deposit");
        funded += v;
        if (funded == deposit) state = State.Funded;
        emit Deposited(msg.sender, v, funded);
        require(krw.transferFrom(tenant, address(this), v), "transfer failed");
    }

    function confirmOpposability(uint64 effectiveAt) external only(civilOracle) {
        require(state == State.Created || state == State.Funded, "bad state");
        opposableAt = effectiveAt;
        emit OpposabilityConfirmed(effectiveAt);
    }

    function approveGuarantee(bytes32 certHash) external only(hug) {
        guaranteed = true;
        emit GuaranteeApproved(certHash);
    }

    function rejectGuarantee() external only(hug) { guaranteeRejected = true; }

    function release() external inState(State.Funded) {
        require(registry.isFresh(), "oracle stale");
        (bytes32 h, , , , ) = registry.props(propertyId);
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
        (bytes32 h, , , , ) = registry.props(propertyId);
        RefundReason reason;
        if (h != rightsSnapshot) reason = RefundReason.RightsChanged;
        else if (guaranteeRejected) reason = RefundReason.GuaranteeRejected;
        else if (state == State.Created && block.timestamp > balanceDate + 7 days)
            reason = RefundReason.NotFunded;
        else revert("no refund condition");

        uint256 amt = funded;
        funded = 0;
        state = State.Cancelled;
        emit Refunded(tenant, amt, reason);
        require(krw.transfer(tenant, amt), "transfer failed");
    }

    function depositReturn() external only(landlord) inState(State.Active) {
        require(!returnDeposited, "already");
        returnDeposited = true;
        emit ReturnDeposited(deposit);
        require(krw.transferFrom(landlord, address(this), deposit), "transfer failed");
    }

    function confirmMoveOut() external only(tenant) inState(State.Active) {
        require(returnDeposited, "not deposited");
        state = State.Closed;
        emit Closed(deposit);
        require(krw.transfer(tenant, deposit), "transfer failed");
    }

    function subrogate() external only(hug) inState(State.Active) {
        require(!returnDeposited && block.timestamp > endDate + 30 days, "not due");
        state = State.Subrogated;
        emit Subrogated(hug, deposit);
        require(krw.transferFrom(hug, tenant, deposit), "transfer failed");
    }

    function isFinished() external view returns (bool) {
        return state == State.Closed || state == State.Expired
            || state == State.Cancelled || state == State.Subrogated;
    }
}
