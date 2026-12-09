import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { keccak256, toBytes } from "viem";
import { useConnection, usePublicClient, useWriteContract } from "wagmi";
import { api, getAdminToken, setAdminToken } from "../lib/api";
import { revertReason, reasonKo } from "../lib/chainTx";
import { factoryAbi } from "../lib/abi";
import { useDeployment, usePoll } from "../lib/hooks";
import { propertyId } from "../lib/rights";
import { Alert, ErrorBox, Field } from "../components/ui";

const toLocal = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
const toUnix = (s: string) => Math.floor(new Date(s).getTime() / 1000);

export function NewContract() {
  const { deployment } = useDeployment();
  const { address: me } = useConnection();
  const pub = usePublicClient();
  const { mutateAsync } = useWriteContract();
  const props = usePoll(() => api.properties(), null);
  const cfg = usePoll(() => api.demoConfig(), null);
  const [no, setNo] = useState("");
  const [landlord, setLandlord] = useState("");
  const [tenant, setTenant] = useState("");
  const [deposit, setDeposit] = useState("200000000");
  const now = useMemo(() => new Date(), []);
  const [balance, setBalance] = useState(toLocal(new Date(now.getTime() + 86400_000)));
  const [end, setEnd] = useState(toLocal(new Date(now.getTime() + 730 * 86400_000)));
  const [docText, setDocText] = useState("전세 계약서(가상) — 서울특별시 가상구 데모로 1");
  const [docHash, setDocHash] = useState("");
  const [token, setToken] = useState(getAdminToken());
  const [result, setResult] = useState<{ tone: "ok" | "bad"; text: string; escrow?: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const chainInfo = usePoll(async () => (no ? api.onchainProperty(no) : null), null, [no]);
  const demo = cfg.data?.roles ?? {};
  const effHash = docHash || keccak256(toBytes(docText));

  async function onFile(f: File | undefined) {
    if (!f) return;
    setDocHash(keccak256(new Uint8Array(await f.arrayBuffer())));  // 계약서 PDF 해시만 온체인에 기록(원본은 오프체인)
  }
  const args = () => ({
    registry_no: no, landlord: landlord || demo.landlord, tenant: tenant || demo.tenant, deposit: Number(deposit),
    balance_date: toUnix(balance), end_date: toUnix(end), doc_hash: effHash,
  });
  const valid = no && Number(deposit) > 0 && toUnix(end) > toUnix(balance);

  async function viaProxy() {
    setBusy(true); setResult(null); setAdminToken(token);
    try { const r = await api.demoCreateEscrow(args()); setResult({ tone: "ok", text: "데모 중개사 키로 에스크로를 생성했습니다.", escrow: r.escrow }); }
    catch (e) { setResult({ tone: "bad", text: e instanceof Error ? e.message : String(e) }); } finally { setBusy(false); }
  }
  async function viaWallet() {
    if (!deployment || !pub) return;
    setBusy(true); setResult(null);
    const a = args();
    try {
      const hash = await mutateAsync({
        address: deployment.EscrowFactory, abi: factoryAbi, functionName: "createEscrow",
        args: [propertyId(no), a.landlord as `0x${string}`, a.tenant as `0x${string}`, BigInt(a.deposit), BigInt(a.balance_date), BigInt(a.end_date), a.doc_hash as `0x${string}`],
      });
      await pub.waitForTransactionReceipt({ hash });
      setResult({ tone: "ok", text: "지갑으로 에스크로를 생성했습니다. 목록에서 확인하세요(인덱서 반영까지 몇 초)." });
    } catch (e) { setResult({ tone: "bad", text: reasonKo(revertReason(e)) }); } finally { setBusy(false); }
  }
  const isBroker = !!me && deployment?.roles.broker?.toLowerCase() === me.toLowerCase();

  return (
    <div className="stack">
      <div><h1>계약 생성 (공인중개사)</h1><p className="muted" style={{ margin: 0 }}>등록 중개사만 Factory로 에스크로를 만들 수 있고, 매물이 등기·보증가능 상태이며 임대인에게 체납이 없어야 합니다. 같은 매물에 진행 중인 계약은 하나만 허용됩니다.</p></div>
      <div className="grid g2">
        <div className="card stack">
          <Field label="매물(가상 등기부)">
            <select value={no} onChange={(e) => setNo(e.target.value)}>
              <option value="">선택…</option>
              {props.data?.map((p) => <option key={p.registryNo} value={p.registryNo}>{p.registryNo} — {p.address}</option>)}
            </select>
          </Field>
          {no && chainInfo.data && (
            chainInfo.data.exists
              ? <Alert tone={chainInfo.data.eligible ? "ok" : "warn"}>체인 등록됨 · HUG 보증 {chainInfo.data.eligible ? "가능" : "미판정(기관 시뮬레이터에서 '보증 가능' 기록 필요)"} · 선순위 채권 {chainInfo.data.seniorDebt.toLocaleString("ko-KR")}원</Alert>
              : <Alert tone="warn">아직 체인에 등록되지 않은 매물입니다(오라클이 반영하는 데 몇 초 걸릴 수 있습니다).</Alert>
          )}
          <Field label="임차인 주소"><input value={tenant} onChange={(e) => setTenant(e.target.value)} placeholder={demo.tenant ?? "0x…"} /></Field>
          <Field label="임대인 주소"><input value={landlord} onChange={(e) => setLandlord(e.target.value)} placeholder={demo.landlord ?? "0x…"} /></Field>
          <Field label="보증금(원)"><input inputMode="numeric" value={deposit} onChange={(e) => setDeposit(e.target.value.replace(/\D/g, ""))} /></Field>
          <div className="grid g2">
            <Field label="잔금일"><input type="datetime-local" value={balance} onChange={(e) => setBalance(e.target.value)} /></Field>
            <Field label="만기일"><input type="datetime-local" value={end} onChange={(e) => setEnd(e.target.value)} /></Field>
          </div>
        </div>

        <div className="card stack">
          <h2>계약서 해시</h2>
          <p className="small muted" style={{ margin: 0 }}>계약서 원본은 오프체인에 두고 해시만 체인에 기록합니다(개인정보 보호, 설계서 7.3). 파일을 고르면 브라우저에서 해시를 계산하며 서버로 전송하지 않습니다.</p>
          <textarea rows={3} value={docText} onChange={(e) => { setDocHash(""); setDocText(e.target.value); }} />
          <input type="file" onChange={(e) => void onFile(e.target.files?.[0])} aria-label="계약서 파일" />
          <div className="small">keccak256: <span className="hash">{effHash}</span></div>

          <h2>생성</h2>
          {isBroker
            ? <button disabled={!valid || busy} onClick={viaWallet}>연결된 중개사 지갑으로 생성</button>
            : <Alert tone="info">연결된 지갑이 등록 중개사가 아닙니다{me ? "" : "(지갑 미연결)"}. 시연에서는 아래 '데모 중개사' 대리 실행을 사용하세요.</Alert>}
          <div className="row">
            <input type="password" placeholder="관리자 토큰" value={token} onChange={(e) => setToken(e.target.value)} style={{ flex: 1 }} aria-label="관리자 토큰" />
            <button className="ghost" disabled={!valid || busy || !token} onClick={viaProxy}>데모 중개사로 생성</button>
          </div>
          <ErrorBox error={result?.tone === "bad" ? result.text : null} />
          {result?.tone === "ok" && <Alert tone="ok">{result.text} {result.escrow && <Link to={`/escrows/${result.escrow}`}>→ 계약 열기</Link>}</Alert>}
        </div>
      </div>
    </div>
  );
}
