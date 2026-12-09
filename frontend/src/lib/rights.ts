/**
 * rightsHash 클라이언트 측 계산 (설계서 7.2). 서버(Python)·컨트랙트(Solidity)와 같은 인코딩이다.
 * 임차인이 서버를 믿지 않고 직접 계산해 체인 값과 대조하는 '공개 검증'의 핵심이다.
 *
 * keccak256(abi.encode(string registryNo, bytes32 ownerIdHash, uint64 lastReceiptNo,
 *                      (uint8 kind, uint256 maxAmount, uint64 receiptNo)[] encumbrances))
 * 권리 목록은 접수번호 오름차순, 말소된 항목 제외. propertyId = keccak256(registryNo).
 */
import { encodeAbiParameters, type Hex, keccak256, toBytes } from "viem";

export const KIND_CODES = { MORTGAGE: 1, SEIZURE: 2, INJUNCTION: 3, LEASE_REGISTRATION: 4 } as const;
export type Kind = keyof typeof KIND_CODES;
export const KIND_LABEL: Record<Kind, string> = {
  MORTGAGE: "근저당", SEIZURE: "가압류", INJUNCTION: "가처분", LEASE_REGISTRATION: "임차권등기",
};

export interface Enc { kind: Kind; maxAmount: number | string | bigint; receiptNo: number | string | bigint }

export function propertyId(registryNo: string): Hex {
  return keccak256(toBytes(registryNo));
}

export function computeRightsHash(registryNo: string, ownerIdHash: Hex, lastReceiptNo: number | string | bigint, encs: Enc[]): Hex {
  if (!/^0x[0-9a-fA-F]{64}$/.test(ownerIdHash)) throw new Error("ownerIdHash 는 32바이트(0x + 64 hex)여야 합니다");
  const sorted = [...encs].sort((a, b) => (BigInt(a.receiptNo) < BigInt(b.receiptNo) ? -1 : BigInt(a.receiptNo) > BigInt(b.receiptNo) ? 1 : 0));
  return keccak256(
    encodeAbiParameters(
      [
        { type: "string" },
        { type: "bytes32" },
        { type: "uint64" },
        { type: "tuple[]", components: [{ type: "uint8" }, { type: "uint256" }, { type: "uint64" }] },
      ],
      [registryNo, ownerIdHash, BigInt(lastReceiptNo), sorted.map((e) => [KIND_CODES[e.kind], BigInt(e.maxAmount), BigInt(e.receiptNo)] as const)],
    ),
  );
}

export const seniorDebt = (encs: Enc[]): bigint =>
  encs.filter((e) => e.kind === "MORTGAGE").reduce((s, e) => s + BigInt(e.maxAmount), 0n);
