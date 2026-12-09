import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useConnection } from "wagmi";
import { api } from "../lib/api";
import { usePoll } from "../lib/hooks";
import { Alert, ErrorBox } from "../components/ui";
import { Timeline } from "../components/Timeline";

export function Notifications() {
  const { address: me } = useConnection();
  const cfg = usePoll(() => api.demoConfig(), null);
  const [addr, setAddr] = useState("");
  useEffect(() => { if (!addr) setAddr(me ?? cfg.data?.roles.tenant ?? ""); }, [me, cfg.data, addr]);
  const valid = /^0x[0-9a-fA-F]{40}$/.test(addr);
  const n = usePoll(() => (valid ? api.notifications(addr) : Promise.resolve(null)), 3000, [addr]);
  const items = n.data?.notifications ?? [];
  const warnings = items.filter((x) => x.severity === "warning");
  const key = `safejeonse.seen.${addr.toLowerCase()}`;

  return (
    <div className="stack">
      <div><h1>알림</h1><p className="muted" style={{ margin: 0 }}>내가 당사자인 계약의 이벤트와, 그 매물의 <b>계약 이후</b> 권리 변동·체납을 알려 줍니다(설계서 8.4: 임차인 앱 → 즉시 알림). 3초마다 갱신합니다.</p></div>
      <div className="card row">
        <div style={{ flex: 1 }}><label>조회할 지갑 주소</label><input className="mono" value={addr} onChange={(e) => setAddr(e.target.value.trim())} placeholder="0x…" /></div>
        {n.data && items.length > 0 && <button className="ghost" onClick={() => { localStorage.setItem(key, String(n.data!.lastId)); void n.reload(); }}>모두 읽음 처리</button>}
      </div>
      <ErrorBox error={n.error} />
      {warnings.length > 0 && <Alert tone="bad"><b>주의 {warnings.length}건</b> — 권리관계 변동·체납·보증 거절이 감지되었습니다. {warnings[warnings.length - 1].title}</Alert>}
      <div className="card">
        {!valid ? <p className="muted">주소를 입력하세요.</p> : items.length === 0 ? <p className="muted">새 알림이 없습니다. <Link to="/demo">시나리오 데모</Link>를 실행하면 데모 임차인 주소로 알림이 생깁니다.</p> : <Timeline events={[...items].reverse()} />}
      </div>
    </div>
  );
}
