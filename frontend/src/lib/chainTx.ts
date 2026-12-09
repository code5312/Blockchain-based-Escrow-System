import { BaseError, ContractFunctionRevertedError } from "viem";

/** viem 오류에서 컨트랙트 revert 사유("rights changed" 등)를 꺼낸다 */
export function revertReason(err: unknown): string {
  if (err instanceof BaseError) {
    const rev = err.walk((e) => e instanceof ContractFunctionRevertedError);
    if (rev instanceof ContractFunctionRevertedError) return rev.reason ?? rev.shortMessage;
    return err.shortMessage;
  }
  return err instanceof Error ? err.message : String(err);
}

export const REASON_KO: Record<string, string> = {
  "rights changed": "계약 시점과 권리관계가 달라졌습니다(근저당 등)",
  "oracle stale": "오라클 생존 신호가 오래되어 안전을 위해 지급을 막았습니다",
  "tax arrears": "임대인에게 국세 체납이 있습니다",
  "no guarantee": "HUG 반환보증이 아직 승인되지 않았습니다",
  "not opposable": "대항력이 아직 발생하지 않았습니다",
  "bad state": "현재 상태에서는 실행할 수 없는 동작입니다",
  "no refund condition": "환불 조건이 아직 충족되지 않았습니다",
  unauthorized: "이 지갑에는 권한이 없습니다",
  "not signed": "양측 서명이 필요합니다",
  "over deposit": "보증금을 초과해 예치할 수 없습니다",
  "not deposited": "임대인이 반환금을 아직 예치하지 않았습니다",
};
export const reasonKo = (r: string): string => (REASON_KO[r] ? `${r} — ${REASON_KO[r]}` : r);
