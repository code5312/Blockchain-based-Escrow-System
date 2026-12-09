import { useState } from "react";
import { api, getAdminToken, setAdminToken } from "../lib/api";
import { usePoll } from "../lib/hooks";
import { Alert, ErrorBox, Field } from "../components/ui";

type FieldDef = { name: string; label: string; def?: string; type?: "text" | "number" | "select" | "bool"; options?: string[] };

function Op({ title, desc, fields, run }: { title: string; desc: string; fields: FieldDef[]; run: (v: Record<string, unknown>) => Promise<unknown> }) {
  const [v, setV] = useState<Record<string, string>>(Object.fromEntries(fields.map((f) => [f.name, f.def ?? (f.type === "bool" ? "true" : "")])));
  const [res, setRes] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function go() {
    setBusy(true); setErr(null); setRes(null);
    try {
      const body: Record<string, unknown> = {};
      for (const f of fields) body[f.name] = f.type === "number" ? Number(v[f.name]) : f.type === "bool" ? v[f.name] === "true" : v[f.name];
      await run(body); setRes("요청을 접수했습니다. 오라클 어댑터가 서명해 체인에 기록합니다(수 초).");
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  }
  return (
    <div className="card stack">
      <div><h3>{title}</h3><p className="small muted" style={{ margin: 0 }}>{desc}</p></div>
      {fields.map((f) => (
        <Field key={f.name} label={f.label}>
          {f.type === "bool" ? <select value={v[f.name]} onChange={(e) => setV({ ...v, [f.name]: e.target.value })}><option value="true">예</option><option value="false">아니오</option></select>
            : f.type === "select" ? <select value={v[f.name]} onChange={(e) => setV({ ...v, [f.name]: e.target.value })}>{f.options!.map((o) => <option key={o}>{o}</option>)}</select>
            : <input value={v[f.name]} onChange={(e) => setV({ ...v, [f.name]: e.target.value })} />}
        </Field>
      ))}
      <button onClick={go} disabled={busy}>{busy ? "처리 중…" : "실행"}</button>
      {res && <Alert tone="ok">{res}</Alert>}
      <ErrorBox error={err} />
    </div>
  );
}

/** 목 기관을 직접 조작하는 관리자 화면. 시연용으로 근저당·체납·전입 같은 사건을 일으킨다. */
export function Admin() {
  const [token, setToken] = useState(getAdminToken());
  const cfg = usePoll(() => api.demoConfig(), null);
  const d = cfg.data?.roles ?? {};
  return (
    <div className="stack">
      <div><h1>기관 시뮬레이터 (관리자)</h1><p className="muted" style={{ margin: 0 }}>등기소·국세청·주민센터·HUG·은행은 모두 가상입니다. 여기서 일으킨 사건은 오라클 어댑터가 기관 키로 서명해 체인에 기록합니다. 시나리오 데모 없이 직접 순서를 짜 볼 수 있습니다.</p></div>
      <div className="card row">
        <input type="password" placeholder="관리자 토큰 (X-Admin-Token)" value={token} onChange={(e) => { setToken(e.target.value); setAdminToken(e.target.value); }} style={{ maxWidth: 360 }} aria-label="관리자 토큰" />
        <span className="small muted">이 탭의 sessionStorage에만 저장됩니다.</span>
      </div>
      <div className="grid g3" style={{ alignItems: "start" }}>
        <Op title="등기소 · 매물 등록" desc="가상 등기부를 열고 권리 스냅샷을 체인에 기록" fields={[{ name: "registry_no", label: "등기 고유번호", def: `DEMO-${Date.now().toString(36).toUpperCase()}` }, { name: "address", label: "주소(가상)", def: "서울특별시 가상구 데모로 1" }, { name: "owner_id", label: "소유자 식별자(가상)", def: "DEMO-OWNER-001" }]} run={api.createProperty} />
        <Op title="등기소 · 근저당 설정" desc="잔금일 당일 근저당 등 권리 변동 접수 → RightsChanged" fields={[{ name: "registry_no", label: "등기 고유번호" }, { name: "kind", label: "종류", type: "select", options: ["MORTGAGE", "SEIZURE", "INJUNCTION", "LEASE_REGISTRATION"] }, { name: "max_amount", label: "채권최고액(원)", type: "number", def: "150000000" }]}
          run={(b) => api.addEncumbrance(String(b.registry_no), { kind: b.kind, max_amount: b.max_amount })} />
        <Op title="국세청 · 체납" desc="임대인의 국세 체납 등록/해제" fields={[{ name: "landlord_address", label: "임대인 주소", def: d.landlord ?? "" }, { name: "arrears", label: "체납 여부", type: "bool", def: "true" }]} run={api.setArrears} />
        <Op title="HUG · 보증 가능 판정" desc="매물이 보증 가능한지 기록(계약 생성 전 필요)" fields={[{ name: "registry_no", label: "등기 고유번호" }, { name: "eligible", label: "보증 가능", type: "bool", def: "true" }]} run={api.eligibility} />
        <Op title="HUG · 보증 승인/거절" desc="에스크로에 대한 반환보증 결정" fields={[{ name: "escrow_address", label: "에스크로 주소" }, { name: "approve", label: "승인", type: "bool", def: "true" }, { name: "cert_no", label: "보증서 번호(가상)", def: "DEMO-CERT-0001" }]} run={api.guarantee} />
        <Op title="HUG · 대위변제" desc="만기+유예 이후 미반환 시 HUG가 대신 지급(HUG 지갑에 잔액 필요)" fields={[{ name: "escrow_address", label: "에스크로 주소" }]} run={api.subrogate} />
        <Op title="주민센터 · 전입신고" desc="전입·확정일자 → 대항력 발생 시각 기록" fields={[{ name: "escrow_address", label: "에스크로 주소" }, { name: "tenant_address", label: "임차인 주소", def: d.tenant ?? "" }]} run={api.moveIn} />
        <Op title="주민센터 · 전출" desc="전출 기록(확장 confirmMoveOutByRecord 용)" fields={[{ name: "escrow_address", label: "에스크로 주소" }]} run={api.moveOut} />
        <Op title="은행 · 예금 입금 → 토큰 발행" desc="원장에 입금하고 원화 예금토큰을 mint(1토큰=1원)" fields={[{ name: "address", label: "받을 주소", def: d.tenant ?? "" }, { name: "amount", label: "금액(원)", type: "number", def: "200000000" }]} run={api.bankDeposit} />
      </div>
    </div>
  );
}
