import { describe, expect, it } from "vitest";
import type { DemoRun, DemoStep } from "../lib/api";
import { stageModel } from "./stageModel";

const DEP = 200_000_000;
const st = (key: string, status: DemoStep["status"] = "ok"): DemoStep => ({ key, title: key, actor: "", status, note: "", txHash: null, revert: null });

function run(steps: DemoStep[], snapshot: DemoRun["snapshot"], extra: Partial<DemoRun> = {}): DemoRun {
  return {
    id: "r", scenario: "B", title: "B", mode: "step", status: "paused", error: null, progress: { done: 0, total: steps.length }, steps,
    snapshot, deposit: DEP, mortgage: 150_000_000, busy: false, context: {}, ...extra,
  };
}

describe("stageModel (시나리오 B 시각화)", () => {
  it("실행 전에는 idle", () => {
    const m = stageModel(run([st("register", "pending")], {}));
    expect(m.phase).toBe("idle");
    expect(m.verdict).toBeNull();
  });

  it("예치 완료: 돈은 에스크로에 있고 통로는 닫혀 있다", () => {
    const m = stageModel(run([st("down_payment"), st("balance_payment")], { state: "Funded", balances: { escrow: DEP, tenant: 0, landlord: 0, hug: 0 }, rightsUnchanged: true }));
    expect(m.holder).toBe("escrow");
    expect(m.gate).toBe("closed");
    expect(m.rights).toBe("same");
    expect(m.escrowBalance).toBe(DEP);
    expect(m.flow).toEqual({ from: "tenant", to: "escrow", kind: "deposit" });
    expect(m.phase).toBe("funded");
  });

  it("근저당 설정: 권리가 changed 로 바뀌지만 아직 지급 시도 전이다", () => {
    const m = stageModel(run([st("balance_payment"), st("mortgage")], { state: "Funded", balances: { escrow: DEP, tenant: 0, landlord: 0, hug: 0 }, rightsUnchanged: false }));
    expect(m.rights).toBe("changed");
    expect(m.phase).toBe("rights-changed");
    expect(m.verdict).toBeNull();
  });

  it("지급 시도가 차단되면 통로는 blocked, 돈은 여전히 에스크로에 있다", () => {
    const m = stageModel(run([st("mortgage"), st("release_blocked", "blocked")], { state: "Funded", balances: { escrow: DEP, tenant: 0, landlord: 0, hug: 0 }, rightsUnchanged: false }));
    expect(m.gate).toBe("blocked");
    expect(m.holder).toBe("escrow");
    expect(m.phase).toBe("blocked");
    expect(m.flow?.kind).toBe("blocked");
    expect(m.verdict?.title).toContain("rights changed");
  });

  it("환불 후: 임차인에게 돌아가고 에스크로는 비며, 결론 문구가 나온다", () => {
    const m = stageModel(run([st("release_blocked", "blocked"), st("refund")], { state: "Cancelled", balances: { escrow: 0, tenant: DEP, landlord: 0, hug: 0 }, rightsUnchanged: false }, { status: "done" }));
    expect(m.holder).toBe("tenant");
    expect(m.escrowBalance).toBe(0);
    expect(m.phase).toBe("refunded");
    expect(m.flow).toEqual({ from: "escrow", to: "tenant", kind: "refund" });
    expect(m.verdict?.tone).toBe("ok");
    expect(m.verdict?.detail).toContain("전액");
  });

  it("지급 완료(시나리오 A): 임대인이 보유, 통로 open", () => {
    const m = stageModel(run([st("release")], { state: "Active", balances: { escrow: 0, tenant: 0, landlord: DEP, hug: 0 }, rightsUnchanged: true }));
    expect(m.holder).toBe("landlord");
    expect(m.gate).toBe("open");
    expect(m.phase).toBe("released");
  });

  it("종료·대위변제 결론", () => {
    expect(stageModel(run([st("move_out")], { state: "Closed", balances: { escrow: 0, tenant: 0, landlord: 0, hug: 0 } })).phase).toBe("closed");
    const sub = stageModel(run([st("subrogate")], { state: "Subrogated", balances: { escrow: 0, tenant: 0, landlord: 0, hug: 0 } }));
    expect(sub.phase).toBe("subrogated");
    expect(sub.flow?.from).toBe("hug");
  });

  it("실패한 단계는 실패로 표시하고 성공 결론을 내지 않는다", () => {
    const m = stageModel(run([st("register"), { ...st("release_blocked", "failed"), note: "권리가 변동되었는데 지급이 실행되었습니다" }], { state: "Active", rightsUnchanged: false }, { status: "failed" }));
    expect(m.phase).toBe("failed");
    expect(m.verdict?.tone).toBe("bad");
    expect(m.verdict?.title).not.toContain("환불");
  });

  it("실행 중인 단계를 알려 준다", () => {
    expect(stageModel(run([st("register"), st("mint", "running")], {})).runningKey).toBe("mint");
  });
});
