import { parseAbi } from "viem";

export const escrowAbi = parseAbi([
  "function sign()",
  "function depositFunds(uint256 v)",
  "function release()",
  "function refund()",
  "function depositReturn()",
  "function confirmMoveOut()",
  "function state() view returns (uint8)",
]);
export const tokenAbi = parseAbi([
  "function approve(address spender, uint256 value) returns (bool)",
  "function allowance(address owner, address spender) view returns (uint256)",
  "function balanceOf(address) view returns (uint256)",
]);
export const factoryAbi = parseAbi([
  "function createEscrow(bytes32 id, address landlord, address tenant, uint256 deposit, uint64 balanceDate, uint64 endDate, bytes32 docHash) returns (address)",
  "function brokers(address) view returns (bool)",
]);
export const registryAbi = parseAbi([
  "function props(bytes32) view returns (bytes32 rightsHash, uint256 seniorDebt, uint64 lastReceiptNo, bool eligible, bool exists)",
]);
