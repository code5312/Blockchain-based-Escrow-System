/**
 * 시나리오 실행 상태(DemoRun) → 시각화 모델. 순수 함수라 화면과 분리해 테스트한다.
 * 화면의 금액·상태·권리 일치 여부는 모두 백엔드가 체인에서 읽어 온 스냅샷(실측)에서 나오며, 애니메이션 전용 가짜 값이 없다.
 */
import type { DemoRun, DemoStep } from "../lib/api";

export type Holder = "tenant" | "escrow" | "landlord" | "hug";
export type FlowKind = "deposit" | "release" | "refund" | "return" | "subrogate" | "blocked";
export interface Flow { from: Holder; to: Holder; kind: FlowKind }

export interface StageModel {
  /** 보증금이 지금 어디에 있는가 */
  holder: Holder;
  /** 에스크로 → 임대인 통로 */
  gate: "closed" | "open" | "blocked";
  /** 계약 시점 권리 스냅샷 대비 */
  rights: "unknown" | "same" | "changed";
  /** 가장 최근에 완료된 단계가 만든 돈의 이동(애니메이션용) */
  flow: Flow | null;
  /** 에스크로 컨트랙트가 실제로 보관 중인 금액(체인 실측) */
  escrowBalance: number;
  /** 단계 진행 상황 */
  phase: "idle" | "setup" | "funded" | "rights-changed" | "blocked" | "refunded" | "released" | "closed" | "subrogated" | "failed";
  verdict: { tone: "ok" | "bad" | "warn" | "info"; title: string; detail: string } | null;
  /** 지금 실행 중인 단계 */
  runningKey: string | null;
}

const FLOW_BY_KEY: Record<string, Flow> = {
  down_payment: { from: "tenant", to: "escrow", kind: "deposit" },
  balance_payment: { from: "tenant", to: "escrow", kind: "deposit" },
  release: { from: "escrow", to: "landlord", kind: "release" },
  release_blocked: { from: "escrow", to: "landlord", kind: "blocked" },
  refund: { from: "escrow", to: "tenant", kind: "refund" },
  return: { from: "landlord", to: "escrow", kind: "return" },
  move_out: { from: "escrow", to: "tenant", kind: "refund" },
  subrogate: { from: "hug", to: "tenant", kind: "subrogate" },
};

const done = (s: DemoStep) => s.status === "ok" || s.status === "blocked";

export function stageModel(run: DemoRun | null): StageModel {
  const empty: StageModel = { holder: "tenant", gate: "closed", rights: "unknown", flow: null, escrowBalance: 0, phase: "idle", verdict: null, runningKey: null };
  if (!run) return empty;

  const steps = run.steps;
  const snap = run.snapshot ?? {};
  const state = snap.state;
  const lastDone = [...steps].reverse().find(done);
  const running = steps.find((s) => s.status === "running");
  const failed = steps.find((s) => s.status === "failed");

  const holder: Holder =
    state === "Active" ? "landlord" : state === "Funded" || (state === "Created" && (snap.balances?.escrow ?? 0) > 0) ? "escrow" : "tenant";

  const rights: StageModel["rights"] = snap.rightsUnchanged === undefined ? "unknown" : snap.rightsUnchanged ? "same" : "changed";

  const blockedStep = steps.find((s) => s.status === "blocked");
  const gate: StageModel["gate"] = state === "Active" ? "open" : blockedStep && state === "Funded" ? "blocked" : "closed";

  let phase: StageModel["phase"] = "setup";
  if (failed) phase = "failed";
  else if (state === "Subrogated") phase = "subrogated";
  else if (state === "Closed") phase = "closed";
  else if (state === "Cancelled") phase = "refunded";
  else if (state === "Active") phase = "released";
  else if (blockedStep && state === "Funded") phase = "blocked";
  else if (state === "Funded" && rights === "changed") phase = "rights-changed";
  else if (state === "Funded") phase = "funded";
  else if (!lastDone && !running) phase = "idle";

  const dep = run.deposit;
  const won = (n: number) => `${n.toLocaleString("ko-KR")}원`;
  let verdict: StageModel["verdict"] = null;
  if (failed) verdict = { tone: "bad", title: "시나리오 실행 실패", detail: failed.note };
  else if (phase === "refunded")
    verdict = { tone: "ok", title: "지급이 막히고 보증금이 환불되었습니다", detail: `임차인은 보증금 ${won(dep)}을 전액 돌려받았고, 임대인은 한 푼도 받지 못했습니다. 소송이나 청구 절차 없이 컨트랙트가 조건을 강제했습니다.` };
  else if (phase === "blocked")
    verdict = { tone: "bad", title: "지급 차단: rights changed", detail: "계약 시점과 권리관계가 달라져 release()가 revert 되었습니다. 돈은 에스크로에 그대로 있습니다." };
  else if (phase === "closed") verdict = { tone: "ok", title: "정상 종료", detail: `만기에 임대인이 반환금을 예치하고 임차인이 확인해 ${won(dep)}이 반환되었습니다.` };
  else if (phase === "subrogated") verdict = { tone: "warn", title: "HUG 대위변제", detail: `임대인이 반환하지 않아 HUG가 임차인에게 ${won(dep)}을 대신 지급했습니다(구상채권 발생).` };
  else if (phase === "released") verdict = { tone: "info", title: "보증금이 임대인에게 지급되었습니다", detail: "권리 불변·체납 없음·보증 승인·대항력 확보·오라클 생존이 모두 확인된 뒤 지급되었습니다." };

  return {
    holder, gate, rights, flow: lastDone ? (FLOW_BY_KEY[lastDone.key] ?? null) : null,
    escrowBalance: snap.balances?.escrow ?? 0, phase, verdict, runningKey: running?.key ?? null,
  };
}
