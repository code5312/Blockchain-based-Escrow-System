import type { ReactNode } from "react";
import { EXPLORER } from "../lib/config";
import { shortHash, STATE_LABEL, STATE_TONE } from "../lib/format";

export const Badge = ({ tone = "muted", children }: { tone?: "ok" | "bad" | "warn" | "info" | "muted"; children: ReactNode }) => (
  <span className={`badge b-${tone}`}>{children}</span>
);

export const StateBadge = ({ state }: { state: string }) => <Badge tone={STATE_TONE[state] ?? "muted"}>{STATE_LABEL[state] ?? state}</Badge>;

export const Alert = ({ tone = "info", children }: { tone?: "ok" | "bad" | "warn" | "info"; children: ReactNode }) => (
  <div className={`alert a-${tone}`} role={tone === "bad" ? "alert" : "status"}>{children}</div>
);

export const Hash = ({ value, tone }: { value?: string | null; tone?: "same" | "diff" }) => (
  <span className={`hash ${tone ?? ""}`} title={value ?? ""}>{value ?? "-"}</span>
);

export function TxLink({ hash }: { hash?: string | null }) {
  if (!hash) return null;
  return EXPLORER ? (
    <a className="mono" href={`${EXPLORER}/tx/${hash}`} target="_blank" rel="noreferrer">{shortHash(hash)}</a>
  ) : (
    <span className="mono" title={hash}>{shortHash(hash)}</span>
  );
}

export const Loading = ({ text = "불러오는 중…" }: { text?: string }) => <p className="muted">{text}</p>;
export const ErrorBox = ({ error }: { error: string | null }) => (error ? <Alert tone="bad">{error}</Alert> : null);

export const Field = ({ label, children }: { label: string; children: ReactNode }) => (
  <div className="field"><label>{label}</label>{children}</div>
);
