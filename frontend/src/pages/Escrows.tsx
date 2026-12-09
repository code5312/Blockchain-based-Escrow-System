import { Link } from "react-router-dom";
import { api } from "../lib/api";
import { dateTime, shortAddr, won } from "../lib/format";
import { usePoll } from "../lib/hooks";
import { ErrorBox, Loading, StateBadge } from "../components/ui";

export function Escrows() {
  const list = usePoll(() => api.escrows(), 5000);
  return (
    <div className="stack">
      <h1>계약(에스크로) 목록</h1>
      <p className="muted" style={{ margin: 0 }}>EscrowFactory가 만든 에스크로만 표시됩니다(가짜 에스크로 방지, 설계서 8.6). 인덱서가 체인 이벤트로 복원한 상태입니다.</p>
      <ErrorBox error={list.error} />
      {list.loading && <Loading />}
      {list.data && list.data.length === 0 && <div className="card">아직 계약이 없습니다. <Link to="/demo">시나리오 데모</Link>를 실행하거나 <Link to="/new">계약을 생성</Link>하세요.</div>}
      {list.data && list.data.length > 0 && (
        <div className="card">
          <table>
            <thead><tr><th>에스크로</th><th>상태</th><th>보증금</th><th>임차인</th><th>임대인</th><th>생성</th></tr></thead>
            <tbody>
              {list.data.map((e) => (
                <tr key={e.address}>
                  <td><Link to={`/escrows/${e.address}`} className="mono">{shortAddr(e.address)}</Link></td>
                  <td><StateBadge state={e.state} /></td><td>{won(e.deposit)}</td>
                  <td className="mono">{shortAddr(e.tenant)}</td><td className="mono">{shortAddr(e.landlord)}</td><td>{dateTime(e.createdAt)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
