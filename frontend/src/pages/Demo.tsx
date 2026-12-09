import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type DemoRun, getAdminToken, setAdminToken } from "../lib/api";
import { usePoll } from "../lib/hooks";
import { Alert, Badge, ErrorBox, TxLink } from "../components/ui";
import { ScenarioStage } from "../scenario/ScenarioStage";

const ICON: Record<string, string> = { pending: "·", running: "…", ok: "✓", blocked: "✕", failed: "!" };
const SCN = [
  { id: "B", title: "B · 잔금일 근저당 설정 시도", desc: "지급이 막히고 환불되는 과정 (핵심 시연)", rec: true },
  { id: "A", title: "A · 정상 거래", desc: "모든 조건 충족 → 지급 → 만기 반환" },
  { id: "C", title: "C · 만기 미반환", desc: "HUG 자동 대위변제" },
];

export function Demo() {
  const [scenario, setScenario] = useState("B");
  const [mode, setMode] = useState<"auto" | "step">("step");
  const [token, setToken] = useState(getAdminToken());
  const [runId, setRunId] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const cfg = usePoll(() => api.demoConfig(), null);
  const past = usePoll(() => api.demoRuns(), 8000);

  const active = (r: DemoRun | null) => !r || r.busy || r.status === "running" || r.status === "created";
  const [last, setLast] = useState<DemoRun | null>(null);
  const run = usePoll(() => (runId ? api.demoRun(runId) : Promise.resolve(null)), runId ? (active(last) ? 1000 : 3000) : null, [runId]);
  useEffect(() => { if (run.data) setLast(run.data); }, [run.data]);
  const r = run.data;

  async function start() {
    setErr(null); setStarting(true); setAdminToken(token);
    try {
      const { id } = await api.demoCreate(scenario, mode);
      setLast(null); setRunId(id);
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); } finally { setStarting(false); }
  }
  async function next(count: number) {
    if (!runId) return;
    setErr(null);
    try { await api.demoNext(runId, count); void run.reload(); } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  }
  const remaining = r ? r.steps.filter((s) => s.status === "pending").length : 0;
  const finished = r?.status === "done" || r?.status === "failed";

  return (
    <div className="stack">
      <div>
        <h1>시나리오 데모</h1>
        <p className="muted" style={{ margin: 0 }}>서버가 역할별 데모 키로 전 과정을 실행합니다. 목 기관 → 오라클 어댑터(EIP-712 서명) → 체인의 실제 경로를 그대로 탑니다. 화면의 금액·상태·해시는 체인에서 읽은 실측값입니다.</p>
      </div>

      <div className="card stack">
        <div className="grid g3">
          {SCN.map((s) => (
            <button key={s.id} className={`scn ${scenario === s.id ? "sel" : ""} ${s.rec ? "rec" : ""}`} onClick={() => setScenario(s.id)} aria-pressed={scenario === s.id}>
              {s.title} {s.rec && <Badge tone="info">추천</Badge>}<div className="small muted" style={{ fontWeight: 400 }}>{s.desc}</div>
            </button>
          ))}
        </div>
        <div className="row">
          <label style={{ margin: 0 }}>실행 방식</label>
          <select value={mode} onChange={(e) => setMode(e.target.value as "auto" | "step")} style={{ width: 300 }}>
            <option value="step">단계별 (발표용: 버튼으로 한 단계씩)</option>
            <option value="auto">자동 (끝까지 한 번에)</option>
          </select>
          <input type="password" placeholder="관리자 토큰 (X-Admin-Token)" value={token} onChange={(e) => setToken(e.target.value)} style={{ width: 260 }} aria-label="관리자 토큰" />
          <button onClick={start} disabled={starting || !token}>{starting ? "시작 중…" : "시나리오 시작"}</button>
        </div>
        <p className="small muted" style={{ margin: 0 }}>관리자 토큰은 이 탭의 sessionStorage에만 보관되며 빌드 결과물에 포함되지 않습니다. 공개 배포에서 누구나 가스를 소진하지 못하도록 시작/다음 단계 실행은 토큰이 필요합니다.</p>
        {cfg.data && cfg.data.timing.subrogationGrace > 900 && scenario === "C" && (
          <Alert tone="warn">이 배포의 대위변제 유예는 {cfg.data.timing.subrogationGrace}초입니다. 로컬 체인에서는 시간을 이동해 시연하지만, 테스트넷에서는 시연용으로 짧은 값을 쓰도록 배포해야 합니다.</Alert>
        )}
        <ErrorBox error={err ?? run.error} />
      </div>

      {r && (
        <div className="grid g2" style={{ alignItems: "start" }}>
          <div className="stack" style={{ gridColumn: "1 / -1" }}>
            <ScenarioStage run={r} />
          </div>

          <div className="card">
            <div className="row spread">
              <h2 style={{ margin: 0 }}>{r.scenario} · {r.title}</h2>
              <Badge tone={r.status === "done" ? "ok" : r.status === "failed" ? "bad" : "info"}>{r.status === "created" ? "준비됨" : r.status === "running" ? "실행 중" : r.status === "paused" ? "다음 단계 대기" : r.status === "done" ? "완료" : "실패"}</Badge>
            </div>
            <p className="small muted">{r.progress.done}/{r.progress.total} 단계</p>
            {r.mode === "step" && !finished && (
              <div className="row" style={{ marginBottom: 10 }}>
                <button onClick={() => next(1)} disabled={r.busy || remaining === 0}>다음 단계 ▶</button>
                <button className="ghost" onClick={() => next(remaining)} disabled={r.busy || remaining === 0}>끝까지 실행</button>
              </div>
            )}
            <ol className="steps">
              {r.steps.map((s) => (
                <li key={s.key}>
                  <span className={`ico ${s.status}`}>{ICON[s.status]}</span>
                  <div>
                    <b>{s.title}</b> <span className="badge b-muted">{s.actor}</span>
                    {s.status === "blocked" && <> <span className="chip">차단됨: {s.revert}</span></>}
                    {s.status === "failed" && <> <span className="chip">실패</span></>}
                    {s.note && <div className="small muted">{s.note}</div>}
                    {s.txHash && <div className="small">tx <TxLink hash={s.txHash} /></div>}
                  </div>
                </li>
              ))}
            </ol>
          </div>

          <div className="card stack">
            <h2>이번 실행의 체인 기록</h2>
            <dl className="kv">
              <dt>등기 고유번호</dt><dd className="mono">{r.context.registryNo ?? "-"}</dd>
              <dt>에스크로</dt><dd>{r.context.escrow ? <Link to={`/escrows/${r.context.escrow}`} className="mono">{r.context.escrow}</Link> : "-"}</dd>
              <dt>컨트랙트 상태</dt><dd>{r.snapshot.state ?? "-"}</dd>
              <dt>에스크로 보관액</dt><dd>{r.snapshot.balances ? `${r.snapshot.balances.escrow.toLocaleString("ko-KR")}원` : "-"}</dd>
              {r.context.rightsHashBefore && (<><dt>권리 해시(계약 시)</dt><dd><span className="hash">{r.context.rightsHashBefore}</span></dd></>)}
              {r.context.rightsHashAfter && (<><dt>권리 해시(변경 후)</dt><dd><span className="hash diff">{r.context.rightsHashAfter}</span></dd></>)}
            </dl>
            {r.context.escrow && <div><Link to={`/escrows/${r.context.escrow}`}>→ 계약 상세·타임라인 보기 (누가 언제 기록했는지)</Link></div>}
            {r.context.registryNo && <div><Link to={`/verify?no=${encodeURIComponent(r.context.registryNo)}`}>→ 공개 검증 화면에서 직접 해시 대조</Link></div>}
          </div>
        </div>
      )}

      {!r && past.data && past.data.length > 0 && (
        <div className="card">
          <h2>최근 실행</h2>
          <table><tbody>
            {past.data.slice(0, 6).map((p) => (
              <tr key={p.id}><td>{p.scenario} · {p.title}</td><td>{p.status}</td><td>{p.progress.done}/{p.progress.total}</td><td><button className="ghost sm" onClick={() => { setLast(null); setRunId(p.id); }}>열기</button></td></tr>
            ))}
          </tbody></table>
        </div>
      )}
    </div>
  );
}
