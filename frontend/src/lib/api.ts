import { API_URL } from "./config";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

const ADMIN_KEY = "safejeonse.adminToken";
export const getAdminToken = (): string => sessionStorage.getItem(ADMIN_KEY) ?? "";
export const setAdminToken = (t: string): void => sessionStorage.setItem(ADMIN_KEY, t);

async function req<T>(path: string, init: RequestInit & { admin?: boolean } = {}): Promise<T> {
  const headers: Record<string, string> = { "content-type": "application/json" };
  if (init.admin) headers["X-Admin-Token"] = getAdminToken();
  const res = await fetch(`${API_URL}${path}`, { ...init, headers: { ...headers, ...(init.headers as Record<string, string> | undefined) } });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const j = await res.json();
      detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch { /* 본문 없음 */ }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}
const post = <T>(path: string, body: unknown, admin = true) => req<T>(path, { method: "POST", body: JSON.stringify(body), admin });

// ---------------------------------------------------------------- 타입
export interface Deployment {
  chainId: number; deployBlock: number; KRWDepositToken: `0x${string}`; PropertyRegistry: `0x${string}`; EscrowFactory: `0x${string}`;
  signWindow: number; refundGrace: number; subrogationGrace: number; heartbeatTtl: number; roles: Record<string, `0x${string}`>;
}
export interface TimelineEvent {
  id: number; name: string; title: string; detail: string; contract: string; blockNumber: number; timestamp: number; txHash: string;
  recordedBy: string; recordedByAddress: string; submittedBy: string; submittedByAddress: string; args: Record<string, unknown>;
  escrow: string | null; propertyId: string | null; severity?: "warning" | "info";
}
export interface EscrowSummary {
  address: `0x${string}`; propertyId: string; tenant: `0x${string}`; landlord: `0x${string}`; deposit: number; balanceDate: number; endDate: number;
  docHash: string; createdAt: number; state: string; funded: number; landlordSigned: boolean; tenantSigned: boolean; guaranteed: boolean;
  guaranteeRejected: boolean; opposableAt: number | null; returnDeposited: boolean; finished: boolean; onchainState?: string; consistent?: boolean;
}
export interface DemoStep {
  key: string; title: string; actor: string; status: "pending" | "running" | "ok" | "blocked" | "failed"; note: string; txHash: string | null; revert: string | null;
}
export interface DemoSnapshot {
  escrow?: string; state?: string; balances?: { escrow: number; tenant: number; landlord: number; hug: number };
  rightsHashOnchain?: string; rightsSnapshot?: string; rightsUnchanged?: boolean; guaranteed?: boolean; opposableAt?: number; chainTime?: number; error?: string;
}
export interface DemoRun {
  id: string; scenario: "A" | "B" | "C"; title: string; mode: "auto" | "step"; status: "created" | "running" | "paused" | "done" | "failed";
  error: string | null; progress: { done: number; total: number }; steps: DemoStep[]; snapshot: DemoSnapshot; deposit: number; mortgage: number | null; busy: boolean;
  context: { registryNo?: string; escrow?: string; tenant?: string; landlord?: string; hug?: string; rightsHashBefore?: string; rightsHashAfter?: string; opposableAt?: number };
}
export interface Certificate {
  registryNo: string; propertyId: string; ownerIdHash: `0x${string}`; lastReceiptNo: number; seniorDebt: number; rightsHash: string;
  encumbrances: { kind: "MORTGAGE" | "SEIZURE" | "INJUNCTION" | "LEASE_REGISTRATION"; maxAmount: number; receiptNo: number }[];
  registrySignature?: string; registrySigner?: string; issuedAt: number;
}
export interface VerifyResult {
  propertyId: string; computedRightsHash: string; matches: boolean; computedSeniorDebt: number; seniorDebtMatches: boolean; diagnosis: string;
  onchain: { exists: boolean; rightsHash: string; seniorDebt: number; lastReceiptNo: number; eligible: boolean };
  signature?: { signer?: string; isRegistryOracle?: boolean; error?: string };
  escrow?: { address: string; rightsSnapshot: string; unchangedSinceContract: boolean; inputMatchesSnapshot: boolean; state: string };
}
export interface OracleStatus {
  isFresh: boolean; heartbeatTtl: number; submitMode: string;
  oracles: Record<string, { address: string; ageSeconds: number | null; lastOk: boolean }>; outbox: { pending: number; sent: number; failed: number };
}
export interface IndexerStatus { head: number; cursor: number; confirmations: number; lag: number; events: number; escrows: number }
export interface AlertRow { id: number; level: string; source: string; message: string; at: string }

// ---------------------------------------------------------------- 호출
export const api = {
  health: () => req<{ ok: boolean }>("/api/health"),
  chain: () => req<{ chainId: number; deployment: Deployment }>("/api/chain"),
  oracleStatus: () => req<OracleStatus>("/api/oracle/status"),
  alerts: () => req<AlertRow[]>("/api/oracle/alerts?limit=8"),
  indexerStatus: () => req<IndexerStatus>("/api/indexer/status"),
  demoConfig: () => req<{ scenarios: { id: string; title: string; steps: number }[]; roles: Record<string, string>; deposit: number; chainId: number; timing: Record<string, number> }>("/api/demo/config"),
  demoCreate: (scenario: string, mode: string) => post<{ id: string }>("/api/demo/runs", { scenario, mode }),
  demoNext: (id: string, count: number) => post<{ started: boolean }>(`/api/demo/runs/${id}/next`, { count }),
  demoRun: (id: string) => req<DemoRun>(`/api/demo/runs/${id}`),
  demoRuns: () => req<DemoRun[]>("/api/demo/runs"),
  demoCreateEscrow: (b: Record<string, unknown>) => post<{ escrow: string; txHash: string }>("/api/demo/escrows", b),
  escrows: (q: Record<string, string> = {}) => req<EscrowSummary[]>(`/api/escrows?${new URLSearchParams(q)}`),
  escrow: (a: string) => req<EscrowSummary>(`/api/escrows/${a}?verify_onchain=true`),
  timeline: (a: string) => req<{ escrow: EscrowSummary; events: TimelineEvent[] }>(`/api/escrows/${a}/timeline`),
  notifications: (addr: string, afterId = 0) => req<{ lastId: number; notifications: TimelineEvent[] }>(`/api/users/${addr}/notifications?after_id=${afterId}`),
  propertyTimeline: (key: string) => req<{ propertyId: string; escrows: string[]; events: TimelineEvent[] }>(`/api/properties/${encodeURIComponent(key)}/timeline`),
  verifyRights: (b: Record<string, unknown>) => post<VerifyResult>("/api/verify/rights", b, false),
  onchainProperty: (no: string) => req<{ exists: boolean; rightsHash: string; seniorDebt: number; lastReceiptNo: number; eligible: boolean }>(`/api/verify/property/${encodeURIComponent(no)}`),
  // 목 기관(관리자)
  properties: () => req<{ registryNo: string; address: string; lastReceiptNo: number }[]>("/mock/registry/properties"),
  certificate: (no: string) => req<Certificate>(`/mock/registry/properties/${encodeURIComponent(no)}/certificate`),
  createProperty: (b: Record<string, unknown>) => post("/mock/registry/properties", b),
  addEncumbrance: (no: string, b: Record<string, unknown>) => post(`/mock/registry/properties/${encodeURIComponent(no)}/encumbrances`, b),
  setArrears: (b: Record<string, unknown>) => post("/mock/tax/arrears", b),
  moveIn: (b: Record<string, unknown>) => post("/mock/civil/move-in", b),
  moveOut: (b: Record<string, unknown>) => post("/mock/civil/move-out", b),
  eligibility: (b: Record<string, unknown>) => post("/mock/hug/eligibility", b),
  guarantee: (b: Record<string, unknown>) => post("/mock/hug/guarantee", b),
  subrogate: (b: Record<string, unknown>) => post("/mock/hug/subrogate", b),
  bankDeposit: (b: Record<string, unknown>) => post("/mock/bank/deposit", b),
};
