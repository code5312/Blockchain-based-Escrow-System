import type { TimelineEvent } from "../lib/api";
import { dateTime } from "../lib/format";
import { TxLink } from "./ui";

const BAD = new Set(["RightsChanged", "TaxArrearsSet", "GuaranteeRejected", "Refunded", "Expired", "ContractCancelled"]);
const GOOD = new Set(["Released", "Closed", "GuaranteeApproved", "Subrogated", "LeaseAssumed", "RenewalReleased"]);

/** 설계서 4장: "누가 이 사실을 기록했는가"가 주소로 남는다. 기록 주체와 제출자를 함께 보여 준다. */
export function Timeline({ events }: { events: TimelineEvent[] }) {
  if (!events.length) return <p className="muted">아직 기록된 이벤트가 없습니다. (인덱서가 체인을 따라잡는 데 몇 초 걸립니다)</p>;
  return (
    <ul className="tl">
      {events.map((e) => (
        <li key={e.id} className={BAD.has(e.name) ? "warning" : GOOD.has(e.name) ? "good" : ""}>
          <span className="pin" />
          <div className="t">{e.title}</div>
          {e.detail && <div className="small">{e.detail}</div>}
          <div className="meta">
            {dateTime(e.timestamp)} · 기록: <b>{e.recordedBy}</b>
            {e.submittedByAddress !== e.recordedByAddress && <> (제출: {e.submittedBy})</>} · 블록 {e.blockNumber} · <TxLink hash={e.txHash} />
          </div>
        </li>
      ))}
    </ul>
  );
}
