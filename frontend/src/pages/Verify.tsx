import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { usePublicClient } from "wagmi";
import { api, type Certificate, type VerifyResult } from "../lib/api";
import { registryAbi } from "../lib/abi";
import { useDeployment } from "../lib/hooks";
import { computeRightsHash, type Enc, type Kind, KIND_LABEL, propertyId, seniorDebt } from "../lib/rights";
import { Alert, ErrorBox, Field, Hash } from "../components/ui";

interface Row { kind: Kind; maxAmount: string; receiptNo: string }
interface Chain { source: "chain" | "api"; exists: boolean; rightsHash: string; lastReceiptNo: number; seniorDebt: number }

/**
 * 공개 검증 (설계서 7.2 / Decision Tree Q6).
 * 1) 열람본 자료로 rightsHash 를 이 브라우저에서 직접 계산하고,
 * 2) 체인에서 값을 직접 읽어(가능하면 RPC 직접, 아니면 API) 대조한다. 기관 서버의 '일치합니다'라는 말을 믿을 필요가 없다.
 */
export function Verify() {
  const [sp] = useSearchParams();
  const { deployment } = useDeployment();
  const pub = usePublicClient();
  const [no, setNo] = useState(sp.get("no") ?? "");
  const [owner, setOwner] = useState("");
  const [last, setLast] = useState("");
  const [rows, setRows] = useState<Row[]>([]);
  const [cert, setCert] = useState<Certificate | null>(null);
  const [chain, setChain] = useState<Chain | null>(null);
  const [server, setServer] = useState<VerifyResult | null>(null);
  const [escrow, setEscrow] = useState("");
  const [err, setErr] = useState<string | null>(null);

  const encs: Enc[] = useMemo(() => rows.map((r) => ({ kind: r.kind, maxAmount: BigInt(r.maxAmount || 0), receiptNo: BigInt(r.receiptNo || 0) })), [rows]);
  const local = useMemo(() => {
    try {
      if (!no || !/^0x[0-9a-fA-F]{64}$/.test(owner) || last === "") return { hash: null as string | null, error: null as string | null };
      return { hash: computeRightsHash(no, owner as `0x${string}`, BigInt(last), encs) as string, error: null };
    } catch (e) { return { hash: null, error: e instanceof Error ? e.message : String(e) }; }
  }, [no, owner, last, encs]);

  async function loadCert() {
    setErr(null); setServer(null);
    try {
      const c = await api.certificate(no);
      setCert(c); setOwner(c.ownerIdHash); setLast(String(c.lastReceiptNo));
      setRows(c.encumbrances.map((e) => ({ kind: e.kind, maxAmount: String(e.maxAmount), receiptNo: String(e.receiptNo) })));
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  }
  async function readChain() {
    if (!no) return;
    try {
      if (pub && deployment) {
        const [rightsHash, debt, lastNo, , exists] = (await pub.readContract({
          address: deployment.PropertyRegistry, abi: registryAbi, functionName: "props", args: [propertyId(no)],
        })) as readonly [string, bigint, bigint, boolean, boolean];
        setChain({ source: "chain", exists, rightsHash, lastReceiptNo: Number(lastNo), seniorDebt: Number(debt) });
        return;
      }
      throw new Error("no rpc");
    } catch {
      try { const r = await api.onchainProperty(no); setChain({ source: "api", ...r }); } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
    }
  }
  useEffect(() => { if (no) void readChain(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [no, deployment, pub]);
  useEffect(() => { if (sp.get("no")) void loadCert(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, []);

  const matches = !!local.hash && !!chain?.exists && local.hash.toLowerCase() === chain.rightsHash.toLowerCase();
  const verdict = !local.hash ? null : !chain ? null : !chain.exists ? "unregistered" : matches ? "match" : "mismatch";

  async function serverVerify() {
    setErr(null);
    try {
      setServer(await api.verifyRights({
        registryNo: no, ownerIdHash: owner, lastReceiptNo: Number(last), registrySignature: cert?.registrySignature, escrowAddress: escrow || undefined,
        encumbrances: rows.map((r) => ({ kind: r.kind, maxAmount: Number(r.maxAmount), receiptNo: Number(r.receiptNo) })),
      }));
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  }
  const upd = (i: number, p: Partial<Row>) => setRows((rs) => rs.map((r, k) => (k === i ? { ...r, ...p } : r)));

  return (
    <div className="stack">
      <div>
        <h1>공개 검증 — 권리관계를 직접 확인</h1>
        <p className="muted" style={{ margin: 0 }}>등기부 열람 자료로 <b>이 브라우저가 직접</b> rightsHash를 계산하고, 체인에 기록된 값과 대조합니다. 기관 서버의 판단을 믿을 필요가 없습니다.</p>
      </div>
      <ErrorBox error={err} />

      <div className="grid g2" style={{ alignItems: "start" }}>
        <div className="card stack">
          <h2>1. 등기부 자료 입력</h2>
          <div className="field inline">
            <div style={{ flex: 1 }}><label>등기 고유번호</label><input value={no} onChange={(e) => setNo(e.target.value)} placeholder="예: DEMO-B-1A2B3C4D" /></div>
            <button className="ghost" onClick={loadCert} disabled={!no}>등기소에서 열람본 받기</button>
          </div>
          <Field label="소유자 식별 해시 (ownerIdHash — 등기소가 제공)"><input className="mono" value={owner} onChange={(e) => setOwner(e.target.value.trim())} placeholder="0x… (32바이트)" /></Field>
          <Field label="마지막 접수번호"><input inputMode="numeric" value={last} onChange={(e) => setLast(e.target.value.replace(/\D/g, ""))} /></Field>
          <div>
            <label>권리 목록 (근저당·가압류 등)</label>
            <table>
              <thead><tr><th>종류</th><th>채권최고액(원)</th><th>접수번호</th><th /></tr></thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={i}>
                    <td><select value={r.kind} onChange={(e) => upd(i, { kind: e.target.value as Kind })}>{(Object.keys(KIND_LABEL) as Kind[]).map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}</select></td>
                    <td><input inputMode="numeric" value={r.maxAmount} onChange={(e) => upd(i, { maxAmount: e.target.value.replace(/\D/g, "") })} /></td>
                    <td><input inputMode="numeric" value={r.receiptNo} onChange={(e) => upd(i, { receiptNo: e.target.value.replace(/\D/g, "") })} /></td>
                    <td><button className="ghost sm" onClick={() => setRows(rows.filter((_, k) => k !== i))} aria-label="행 삭제">삭제</button></td>
                  </tr>
                ))}
                {rows.length === 0 && <tr><td colSpan={4} className="muted">권리 없음</td></tr>}
              </tbody>
            </table>
            <button className="ghost sm" onClick={() => setRows([...rows, { kind: "MORTGAGE", maxAmount: "0", receiptNo: String(Number(last || 0) + 1) }])}>+ 행 추가</button>
          </div>
          <div className="small muted">선순위 채권(근저당 합계): <b>{seniorDebt(encs).toLocaleString("ko-KR")}원</b></div>
          {cert && (
            <div className="row">
              <span className="small muted">조작 시연:</span>
              <button className="ghost sm" onClick={() => setRows([])}>권리 숨기기(근저당 삭제)</button>
              <button className="ghost sm" onClick={() => setLast(String(Number(last || 0) + 1))}>접수번호 +1</button>
              <button className="ghost sm" onClick={() => void loadCert()}>원본 복원</button>
            </div>
          )}
        </div>

        <div className="card stack">
          <h2>2. 직접 계산 vs 체인 기록</h2>
          <div><label>이 브라우저가 계산한 rightsHash</label>{local.hash ? <Hash value={local.hash} tone={verdict === "match" ? "same" : verdict === "mismatch" ? "diff" : undefined} /> : <span className="muted small">{local.error ?? "입력을 채우면 계산됩니다"}</span>}</div>
          <div>
            <label>체인에 기록된 rightsHash {chain && <span className="badge b-muted">{chain.source === "chain" ? "RPC 직접 조회" : "API 경유"}</span>}</label>
            {chain ? (chain.exists ? <Hash value={chain.rightsHash} /> : <span className="muted small">체인에 등록되지 않은 매물</span>) : <span className="muted small">등기 고유번호를 입력하세요</span>}
          </div>
          {verdict === "match" && <Alert tone="ok"><b>일치</b> — 입력한 등기부 자료가 체인에 기록된 권리 스냅샷과 같습니다.</Alert>}
          {verdict === "mismatch" && (
            <Alert tone="bad"><b>불일치</b> — {chain && Number(last) < chain.lastReceiptNo ? `입력한 접수번호(${last})가 체인(${chain.lastReceiptNo})보다 낮습니다. 열람본이 오래되었거나 그 이후 새 접수(근저당 등)가 있었습니다.` : chain && Number(last) > chain.lastReceiptNo ? `입력 접수번호가 체인(${chain.lastReceiptNo})보다 높습니다. 오라클 반영이 지연되었을 수 있습니다.` : "소유자·권리 목록·등기번호 중 하나가 다릅니다."}</Alert>
          )}
          {verdict === "unregistered" && <Alert tone="warn">체인에 등록되지 않은 매물입니다.</Alert>}
          {chain?.exists && <p className="small muted" style={{ margin: 0 }}>체인 기준: 마지막 접수번호 {chain.lastReceiptNo} · 선순위 채권 {chain.seniorDebt.toLocaleString("ko-KR")}원</p>}

          <hr style={{ border: 0, borderTop: "1px solid var(--line)", width: "100%" }} />
          <h2>3. 서버 교차 확인 (선택)</h2>
          <Field label="에스크로 주소 (선택 — 계약 시점 스냅샷과도 비교)"><input className="mono" value={escrow} onChange={(e) => setEscrow(e.target.value.trim())} placeholder="0x…" /></Field>
          <button className="ghost" onClick={serverVerify} disabled={!no || !owner || last === ""}>서버에 검증 요청</button>
          {server && (
            <div className="stack small">
              <Alert tone={server.matches ? "ok" : "bad"}>{server.diagnosis}</Alert>
              {server.signature && <div>열람본 서명자: <span className="mono">{server.signature.signer ?? server.signature.error}</span> {server.signature.isRegistryOracle ? <span className="badge b-ok">체인의 등기소 오라클과 일치</span> : <span className="badge b-bad">등기소 오라클이 아님</span>}</div>}
              {server.escrow && <div>에스크로 <span className="badge b-info">{server.escrow.state}</span> · 계약 이후 권리 {server.escrow.unchangedSinceContract ? <span className="badge b-ok">불변</span> : <span className="badge b-bad">변동됨</span>} · 입력값이 계약 시점 스냅샷과 {server.escrow.inputMatchesSnapshot ? "같음" : "다름"}</div>}
            </div>
          )}
          <p className="small muted" style={{ margin: 0 }}>한계: ownerIdHash는 등기소 비밀키 HMAC이라 임차인이 재계산할 수 없어 등기소가 제공·서명한 값을 씁니다. 소유자 식별 자체는 등기소를 신뢰합니다(docs/CHANGES.md B4).</p>
        </div>
      </div>
    </div>
  );
}
