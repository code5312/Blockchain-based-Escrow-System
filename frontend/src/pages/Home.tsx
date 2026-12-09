import { Link } from "react-router-dom";
import { api } from "../lib/api";
import { CHAIN } from "../lib/config";
import { shortAddr } from "../lib/format";
import { useDeployment, usePoll } from "../lib/hooks";
import { Alert, Badge } from "../components/ui";

const CONDITIONS = ["권리관계가 계약 시점과 같다", "임대인에게 국세 체납이 없다", "HUG 반환보증이 승인되었다", "대항력(전입·확정일자)이 생겼다", "오라클이 10분 이내에 생존 신호를 보냈다"];

export function Home() {
  const { deployment } = useDeployment();
  const oracle = usePoll(() => api.oracleStatus(), 4000);
  const idx = usePoll(() => api.indexerStatus(), 4000);
  const alerts = usePoll(() => api.alerts(), 8000);
  const o = oracle.data;
  return (
    <div className="stack">
      <div>
        <h1>전세 보증금을, 조건이 맞을 때만 움직이는 에스크로에</h1>
        <p className="muted" style={{ margin: "4px 0 0", maxWidth: 760 }}>
          보증금이 임대인 계좌가 아닌 스마트 컨트랙트로 들어갑니다. 아래 조건이 <b>지급 순간에 모두</b> 확인될 때만 임대인에게 지급되고, 조건이 깨지면 임차인에게 환불됩니다. 만기에 반환되지 않으면 HUG가 대위변제합니다.
        </p>
      </div>
      <div className="grid g2">
        <div className="card">
          <h2>지급 조건 (release)</h2>
          <ol style={{ margin: 0, paddingLeft: 20 }}>{CONDITIONS.map((c) => <li key={c}>{c}</li>)}</ol>
          <div className="row" style={{ marginTop: 14 }}>
            <Link className="btn" to="/demo">▶ 시나리오 B 보기 (잔금일 근저당)</Link>
            <Link to="/verify">권리관계 직접 검증 →</Link>
          </div>
        </div>
        <div className="card stack">
          <h2>시스템 상태</h2>
          <dl className="kv">
            <dt>체인</dt><dd>{CHAIN.name} ({CHAIN.id}) {deployment && <span className="muted small">· Registry {shortAddr(deployment.PropertyRegistry)}</span>}</dd>
            <dt>오라클 생존</dt><dd>{o ? <Badge tone={o.isFresh ? "ok" : "bad"}>{o.isFresh ? "정상 — 지급 가능" : "정지 — 지급 차단(fail-safe)"}</Badge> : "…"}</dd>
            {o && Object.entries(o.oracles).map(([k, v]) => <><dt key={`k${k}`}>{k === "registry_oracle" ? "등기소 오라클" : "국세청 오라클"}</dt><dd key={k}>{v.ageSeconds == null ? "신호 없음" : `${v.ageSeconds}초 전`} {v.lastOk ? "" : <Badge tone="bad">최근 전송 실패</Badge>}</dd></>)}
            <dt>오라클 큐</dt><dd>{o ? `대기 ${o.outbox.pending} · 완료 ${o.outbox.sent} · 실패 ${o.outbox.failed}` : "…"} {o && <span className="muted small">(제출: {o.submitMode === "sig" ? "EIP-712 서명" : "직접"})</span>}</dd>
            <dt>인덱서</dt><dd>{idx.data ? `블록 ${idx.data.cursor}/${idx.data.head} · 지연 ${idx.data.lag} · 이벤트 ${idx.data.events}건` : "…"}</dd>
          </dl>
          {(oracle.error || idx.error) && <Alert tone="bad">백엔드 응답 없음: {oracle.error ?? idx.error}</Alert>}
        </div>
      </div>
      {alerts.data && alerts.data.length > 0 && (
        <div className="card"><h2>최근 알림 로그</h2><table><tbody>{alerts.data.map((a) => <tr key={a.id}><td><Badge tone={a.level === "ERROR" ? "bad" : "warn"}>{a.level}</Badge></td><td>{a.source}</td><td>{a.message}</td></tr>)}</tbody></table></div>
      )}
      <Alert tone="warn"><b>한계:</b> 오라클(기관 데이터를 체인에 올리는 주체)을 신뢰해야 하고, 법적 효력은 없으며, 이 데모는 가상 기관·테스트넷 범위입니다.</Alert>
    </div>
  );
}
