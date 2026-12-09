import { describe, expect, it } from "vitest";
import { computeRightsHash, propertyId, seniorDebt, type Enc } from "./rights";

// contracts/test/RightsHash.t.sol, backend/tests/test_rights.py 와 같은 골든 벡터 (3개 언어 교차 검증)
const OWNER = `0x${"11".repeat(32)}` as const;
const ENCS: Enc[] = [
  { kind: "MORTGAGE", maxAmount: 150_000_000, receiptNo: 2 },
  { kind: "SEIZURE", maxAmount: 5_000, receiptNo: 3 },
];
const GOLDEN = "0x97133e33f84b7c44a082b63de77119eaac62594e597b8c01258c4a9f02ec176b";

describe("rightsHash (설계서 7.2)", () => {
  it("Solidity/Python 과 같은 골든 벡터를 낸다", () => {
    expect(computeRightsHash("1101-2026-000001", OWNER, 3, ENCS)).toBe(GOLDEN);
    expect(propertyId("1101-2026-000001")).toBe("0x01fb69dd18128ac5e2c0f8993b60c207d1dfe3ab7f1b04b724a5b1cab67f9d26");
  });
  it("권리 목록 순서는 결과에 영향이 없다(접수번호로 정렬)", () => {
    expect(computeRightsHash("1101-2026-000001", OWNER, 3, [...ENCS].reverse())).toBe(GOLDEN);
  });
  it("무엇이든 하나라도 바뀌면 값이 달라진다", () => {
    const base = computeRightsHash("X", OWNER, 3, ENCS);
    expect(computeRightsHash("Y", OWNER, 3, ENCS)).not.toBe(base);
    expect(computeRightsHash("X", `0x${"22".repeat(32)}`, 3, ENCS)).not.toBe(base);
    expect(computeRightsHash("X", OWNER, 4, ENCS)).not.toBe(base);
    expect(computeRightsHash("X", OWNER, 3, ENCS.slice(0, 1))).not.toBe(base);
    expect(computeRightsHash("X", OWNER, 3, [{ ...ENCS[0], maxAmount: 150_000_001 }, ENCS[1]])).not.toBe(base);
  });
  it("잘못된 ownerIdHash 는 거부한다", () => {
    expect(() => computeRightsHash("X", "0x1234" as never, 1, [])).toThrow();
  });
  it("선순위 채권은 근저당 채권최고액의 합", () => {
    expect(seniorDebt(ENCS)).toBe(150_000_000n);
  });
});
