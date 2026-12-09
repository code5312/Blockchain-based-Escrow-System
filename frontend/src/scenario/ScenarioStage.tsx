import type { DemoRun } from "../lib/api";
import { shortHash, wonShort } from "../lib/format";
import { Hash } from "../components/ui";
import { type Holder, stageModel } from "./stageModel";

function Party({ id, who, sub, holder, deposit, escrowBalance, vault, running }: {
  id: Holder; who: string; sub: string; holder: Holder; deposit: number; escrowBalance: number; vault?: boolean; running?: boolean;
}) {
  const holds = holder === id;
  const amount = id === "escrow" ? escrowBalance : holds ? deposit : 0;
  return (
    <div className={`party ${holds ? "holds" : ""} ${vault ? "vault" : ""}`} aria-label={`${who}${holds ? " — 보증금 보관 중" : ""}`}>
      <div className="who">{vault ? "🔒 " : ""}{who}</div>
      <div className="sub">{sub}</div>
      {amount > 0 ? <div><span className="coin">{wonShort(amount)}</span></div> : <div><span className="coin none">{running ? "처리 중…" : "—"}</span></div>}
    </div>
  );
}

/** 시나리오 시각화. 금액·상태·해시는 모두 체인 실측 스냅샷에서 나온다(stageModel 참고). */
export function ScenarioStage({ run }: { run: DemoRun | null }) {
  const m = stageModel(run);
  const snap = run?.snapshot ?? {};
  const f = m.flow;
  const deposit = run?.deposit ?? 200_000_000;

  const p1 = f && ((f.from === "tenant" && f.to === "escrow") ? "flow-fwd" : (f.from === "escrow" && f.to === "tenant") ? "flow-back" : "");
  const p2 = m.gate === "blocked" ? "blocked" : f && ((f.from === "escrow" && f.to === "landlord" && f.kind === "release") ? "flow-fwd" : (f.from === "landlord" && f.to === "escrow") ? "flow-back" : "");
  const rightsClass = m.rights === "same" ? "same" : m.rights === "changed" ? "changed" : "";

  return (
    <div className="stage" aria-live="polite">
      <div className={`rights-bar ${rightsClass}`}>
        <b>권리관계(등기)</b>
        {m.rights === "unknown" && <span className="muted small">계약 생성 후 계약 시점의 권리 스냅샷과 비교합니다</span>}
        {m.rights === "same" && <span className="badge b-ok">✔ 계약 시점과 동일</span>}
        {m.rights === "changed" && <span className="badge b-bad">✖ 변경 감지 — 근저당 {run?.mortgage ? wonShort(run.mortgage) : ""} 설정</span>}
        {snap.rightsSnapshot && (
          <span className="small">계약 시점 <Hash value={shortHash(snap.rightsSnapshot, 12)} /> → 현재 체인 <Hash value={shortHash(snap.rightsHashOnchain, 12)} tone={m.rights === "changed" ? "diff" : "same"} /></span>
        )}
      </div>

      <div className="parties">
        <Party id="tenant" who="임차인" sub="보증금을 내는 사람" holder={m.holder} deposit={deposit} escrowBalance={m.escrowBalance} />
        <div className={`pipe ${p1}`}><span className="arrow">{p1 === "flow-back" ? "◀" : "▶"}</span></div>
        <Party id="escrow" who="에스크로 컨트랙트" sub="조건이 맞을 때만 지급" holder={m.holder} deposit={deposit} escrowBalance={m.escrowBalance} vault running={!!m.runningKey} />
        <div className={`pipe ${p2}`}>
          {m.gate === "blocked" ? <span className="gate" title="지급 차단">⛔</span> : m.gate === "open" ? <span className="gate" title="지급됨">✅</span> : <span className="gate" style={{ opacity: .5 }}>🔒</span>}
          <span className="arrow">▶</span>
        </div>
        <Party id="landlord" who="임대인" sub="조건 충족 시에만 수령" holder={m.holder} deposit={deposit} escrowBalance={m.escrowBalance} />
      </div>

      {m.gate === "blocked" && (
        <p style={{ textAlign: "center", marginTop: 8 }}>
          <span className="chip">release() → revert: rights changed</span> <span className="small muted">지급이 막혔습니다. 돈은 에스크로에 그대로 있습니다.</span>
        </p>
      )}
      {f?.kind === "subrogate" && <p style={{ textAlign: "center", marginTop: 8 }}><span className="badge b-warn">HUG → 임차인 대위변제</span></p>}

      {m.verdict && (
        <div className={`verdict a-${m.verdict.tone}`} role="status">
          <h3>{m.verdict.title}</h3>
          <div>{m.verdict.detail}</div>
        </div>
      )}

      {run?.scenario === "B" && (m.phase === "rights-changed" || m.phase === "blocked" || m.phase === "refunded") && (
        <div className="compare" style={{ marginTop: 14 }}>
          <div className="card flat">
            <h3>기존 절차였다면 <span className="badge b-bad">위험</span></h3>
            <p className="small" style={{ margin: 0 }}>잔금 {wonShort(deposit)}이 임대인 개인 계좌로 바로 송금된 뒤 근저당이 설정됩니다. 같은 날 설정된 근저당이 다음 날 0시에 생기는 대항력보다 앞서 보증금이 후순위로 밀리고, 회수에는 보증기관 청구·소송이 수개월 걸립니다. (설계서 2.2)</p>
          </div>
          <div className="card flat">
            <h3>SafeJeonse에서는 <span className="badge b-ok">차단</span></h3>
            <p className="small" style={{ margin: 0 }}>돈이 에스크로에 있고, 지급 순간 권리를 다시 읽어 계약 시점과 비교합니다. 달라졌으므로 지급이 revert 되고 임차인이 즉시 환불받습니다. (설계서 8.2)</p>
          </div>
        </div>
      )}
    </div>
  );
}
