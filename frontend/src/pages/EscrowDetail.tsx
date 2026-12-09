import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useConnection, usePublicClient, useWriteContract } from "wagmi";
import { api } from "../lib/api";
import { revertReason, reasonKo } from "../lib/chainTx";
import { escrowAbi, tokenAbi } from "../lib/abi";
import { dateTime, shortAddr, won } from "../lib/format";
import { roleLabel, useDeployment, usePoll } from "../lib/hooks";
import { Alert, ErrorBox, Loading, StateBadge } from "../components/ui";
import { Timeline } from "../components/Timeline";

const STEPS = ["Created", "Funded", "Active", "Closed"];

export function EscrowDetail() {
  const { address = "" } = useParams();
  const { deployment } = useDeployment();
  const { address: me } = useConnection();
  const pub = usePublicClient();
  const { mutateAsync } = useWriteContract();
  const summary = usePoll(() => api.escrow(address), 3000, [address]);
  const tl = usePoll(() => api.timeline(address), 3000, [address]);
  const [msg, setMsg] = useState<{ tone: "ok" | "bad" | "info"; text: string } | null>(null);
  const [amount, setAmount] = useState("");
  const [busy, setBusy] = useState(false);

  const s = summary.data;
  if (summary.error && !s) return <ErrorBox error={summary.error} />;
  if (!s) return <Loading />;
  const esc = s.address;
  const isTenant = me?.toLowerCase() === s.tenant.toLowerCase();
  const isLandlord = me?.toLowerCase() === s.landlord.toLowerCase();
  const remaining = s.deposit - s.funded;

  async function run(label: string, fn: () => Promise<`0x${string}`[]>) {
    if (!pub) return;
    setBusy(true); setMsg({ tone: "info", text: `${label}: 지갑에서 승인해 주세요…` });
    try {
      for (const h of await fn()) await pub.waitForTransactionReceipt({ hash: h });
      setMsg({ tone: "ok", text: `${label} 완료. 인덱서가 반영하는 데 몇 초 걸립니다.` });
      void summary.reload(); void tl.reload();
    } catch (e) { setMsg({ tone: "bad", text: `${label} 실패: ${reasonKo(revertReason(e))}` }); } finally { setBusy(false); }
  }
  const call = (fn: "sign" | "release" | "refund" | "depositReturn" | "confirmMoveOut", args: readonly [] = []) =>
    mutateAsync({ address: esc, abi: escrowAbi, functionName: fn, args } as never);
  async function approveIfNeeded(owner: `0x${string}`, need: bigint): Promise<`0x${string}`[]> {
    if (!pub || !deployment) return [];
    const cur = (await pub.readContract({ address: deployment.KRWDepositToken, abi: tokenAbi, functionName: "allowance", args: [owner, esc] })) as bigint;
    return cur >= need ? [] : [await mutateAsync({ address: deployment.KRWDepositToken, abi: tokenAbi, functionName: "approve", args: [esc, need] })];
  }
  /** 컨트랙트가 지금 이 동작을 허용하는지 미리 시뮬레이션(가스를 쓰지 않는다) */
  async function check(fn: "release" | "refund") {
    if (!pub) return;
    try {
      await pub.simulateContract({ address: esc, abi: escrowAbi, functionName: fn, account: me ?? "0x0000000000000000000000000000000000000001" });
      setMsg({ tone: "ok", text: `${fn}() 사전 점검: 지금 실행 가능합니다.` });
    } catch (e) { setMsg({ tone: "info", text: `${fn}() 사전 점검: 지금은 실행할 수 없습니다 → ${reasonKo(revertReason(e))}` }); }
  }

  const idx = STEPS.indexOf(s.state);
  const party = { landlord: s.landlord, tenant: s.tenant };
  return (
    <div className="stack">
      <div className="row spread">
        <div><h1>계약 상세</h1><span className="mono muted">{esc}</span></div>
        <div className="row"><StateBadge state={s.state} />{s.consistent === false && <span className="badge b-bad">색인≠체인 불일치</span>}{s.consistent && <span className="badge b-ok" title="이벤트로 복원한 상태가 체인 state()와 일치">체인과 일치</span>}</div>
      </div>

      <div className="card">
        <div className="row" aria-label="진행 상태">
          {STEPS.map((x, i) => (
            <span key={x} className={`badge ${s.state === x ? "b-info" : idx >= i && idx >= 0 ? "b-ok" : "b-muted"}`}>{i + 1}. {x === "Created" ? "생성" : x === "Funded" ? "예치 완료" : x === "Active" ? "지급(계약 중)" : "종료"}</span>
          ))}
          {["Cancelled", "Expired", "Subrogated"].includes(s.state) && <StateBadge state={s.state} />}
        </div>
      </div>

      <div className="grid g2">
        <div className="card">
          <h2>계약 정보</h2>
          <dl className="kv">
            <dt>임차인</dt><dd className="mono">{s.tenant} {roleLabel(s.tenant, deployment, party) === "임차인" && me?.toLowerCase() === s.tenant.toLowerCase() && <b>(나)</b>}</dd>
            <dt>임대인</dt><dd className="mono">{s.landlord} {isLandlord && <b>(나)</b>}</dd>
            <dt>보증금</dt><dd>{won(s.deposit)}</dd>
            <dt>예치 현황</dt><dd>{won(s.funded)} / {won(s.deposit)}</dd>
            <dt>서명</dt><dd>임대인 {s.landlordSigned ? "✔" : "—"} · 임차인 {s.tenantSigned ? "✔" : "—"}</dd>
            <dt>HUG 보증</dt><dd>{s.guaranteed ? "승인" : s.guaranteeRejected ? "거절" : "대기"}</dd>
            <dt>대항력 시각</dt><dd>{dateTime(s.opposableAt)}</dd>
            <dt>잔금일 / 만기</dt><dd>{dateTime(s.balanceDate)} / {dateTime(s.endDate)}</dd>
            <dt>계약서 해시</dt><dd className="mono">{s.docHash}</dd>
          </dl>
          <p className="small"><Link to={`/verify`}>→ 권리관계 공개 검증</Link></p>
        </div>

        <div className="card stack">
          <h2>내 지갑으로 실행</h2>
          {!me && <Alert tone="info">지갑을 연결하면 역할(임차인·임대인)에 맞는 동작이 활성화됩니다. 시나리오 데모는 지갑 없이도 볼 수 있습니다.</Alert>}
          {me && <p className="small muted">연결됨: {shortAddr(me)} ({isTenant ? "임차인" : isLandlord ? "임대인" : "제3자 — 지급·환불은 누구나 호출 가능"})</p>}
          {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}

          {s.state === "Created" && (isTenant || isLandlord) && (isTenant ? !s.tenantSigned : !s.landlordSigned) && (
            <button disabled={busy} onClick={() => run("서명", async () => [await call("sign")])}>계약서에 서명</button>
          )}
          {s.state === "Created" && isTenant && s.landlordSigned && s.tenantSigned && remaining > 0 && (
            <div className="stack">
              <div className="field inline">
                <div style={{ flex: 1 }}><label>예치 금액(원) — 남은 금액 {won(remaining)}</label><input inputMode="numeric" value={amount} onChange={(e) => setAmount(e.target.value.replace(/\D/g, ""))} placeholder={String(remaining)} /></div>
                <button className="ghost" onClick={() => setAmount(String(Math.floor(s.deposit / 10)))}>계약금 10%</button>
                <button className="ghost" onClick={() => setAmount(String(remaining))}>남은 전액</button>
              </div>
              <button disabled={busy} onClick={() => {
                const v = BigInt(amount || remaining);
                void run("보증금 예치", async () => [...(await approveIfNeeded(me!, v)), await mutateAsync({ address: esc, abi: escrowAbi, functionName: "depositFunds", args: [v] })]);
              }}>에스크로에 예치 (토큰 승인 포함)</button>
              <p className="small muted">보증금 토큰은 은행 목 서비스(기관 시뮬레이터)에서 입금하면 발행됩니다.</p>
            </div>
          )}
          {(s.state === "Funded" || s.state === "Created") && (
            <div className="row">
              {s.state === "Funded" && <button className="ghost" onClick={() => void check("release")}>지급 가능? (사전 점검)</button>}
              {s.state === "Funded" && <button disabled={busy} onClick={() => run("지급(release)", async () => [await call("release")])}>release() 호출</button>}
              <button className="ghost" onClick={() => void check("refund")}>환불 가능? (사전 점검)</button>
              <button className="danger" disabled={busy} onClick={() => run("환불(refund)", async () => [await call("refund")])}>refund() 호출</button>
            </div>
          )}
          {s.state === "Active" && isLandlord && !s.returnDeposited && (
            <button disabled={busy} onClick={() => run("반환금 예치", async () => [...(await approveIfNeeded(me!, BigInt(s.deposit))), await call("depositReturn")])}>만기: 반환금 예치</button>
          )}
          {s.state === "Active" && isTenant && s.returnDeposited && (
            <button disabled={busy} onClick={() => run("퇴거 확인", async () => [await call("confirmMoveOut")])}>퇴거 확인 → 보증금 반환받기</button>
          )}
          {s.finished && <Alert tone="info">종료된 계약입니다. 종료 상태에서는 어떤 함수도 토큰을 옮길 수 없습니다.</Alert>}
        </div>
      </div>

      <div className="card">
        <h2>타임라인 — 누가·언제·무엇을 기록했는가</h2>
        <ErrorBox error={tl.error} />
        <Timeline events={tl.data?.events ?? []} />
      </div>
    </div>
  );
}
