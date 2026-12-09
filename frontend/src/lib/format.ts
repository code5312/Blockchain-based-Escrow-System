export const won = (n: number | string | bigint): string => `${BigInt(n).toLocaleString("ko-KR")}원`;

/** 2억, 1억 5천만 원 같은 짧은 표기 */
export function wonShort(n: number | bigint): string {
  const v = BigInt(n);
  if (v === 0n) return "0원";
  const eok = v / 100_000_000n;
  const man = (v % 100_000_000n) / 10_000n;
  const parts: string[] = [];
  if (eok > 0n) parts.push(`${eok.toLocaleString("ko-KR")}억`);
  if (man > 0n) parts.push(`${man.toLocaleString("ko-KR")}만`);
  return parts.length ? `${parts.join(" ")} 원` : `${v.toLocaleString("ko-KR")}원`;
}

export const shortAddr = (a?: string | null): string => (a ? `${a.slice(0, 6)}…${a.slice(-4)}` : "-");
export const shortHash = (h?: string | null, n = 10): string => (h ? `${h.slice(0, n)}…${h.slice(-4)}` : "-");

export function dateTime(unixSeconds: number | null | undefined): string {
  if (!unixSeconds) return "-";
  return new Date(unixSeconds * 1000).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", hour12: false });
}

export const STATE_LABEL: Record<string, string> = {
  Created: "계약 생성", Funded: "예치 완료", Active: "보증금 지급됨(계약 중)", Closed: "종료(반환 완료)",
  Expired: "만료(미서명)", Cancelled: "취소·환불", Subrogated: "HUG 대위변제",
};
export const STATE_TONE: Record<string, "info" | "warn" | "ok" | "bad" | "muted"> = {
  Created: "info", Funded: "warn", Active: "ok", Closed: "muted", Expired: "muted", Cancelled: "bad", Subrogated: "warn",
};
