import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import type { Deployment } from "./api";

/** 주기적으로 조회한다. 컴포넌트가 사라지면 중단하고, 요청이 겹치면 건너뛴다. */
export function usePoll<T>(fn: () => Promise<T>, intervalMs: number | null, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const busy = useRef(false);
  const fnRef = useRef(fn);
  fnRef.current = fn;

  const reload = useCallback(async () => {
    if (busy.current) return;
    busy.current = true;
    try {
      setData(await fnRef.current());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      busy.current = false;
      setLoading(false);
    }
  }, []);

  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => {
    setLoading(true);
    void reload();
    if (intervalMs == null) return;
    const t = setInterval(() => void reload(), intervalMs);
    return () => clearInterval(t);
  }, [intervalMs, reload, ...deps]);

  return { data, error, loading, reload };
}

export const DeploymentContext = createContext<{ deployment: Deployment | null; error: string | null }>({ deployment: null, error: null });
export const useDeployment = () => useContext(DeploymentContext);

const ROLE_NAMES: Record<string, string> = {
  bank: "에스크로 은행", hug: "HUG", registryOracle: "등기소 오라클", taxOracle: "국세청 오라클", civilOracle: "주민센터 오라클", admin: "관리자", broker: "공인중개사",
};

/** 주소 → 역할 이름(기관 주소 + 계약 당사자) */
export function roleLabel(addr: string | undefined, dep: Deployment | null, party?: { landlord?: string; tenant?: string }, demo?: Record<string, string>): string | null {
  if (!addr) return null;
  const a = addr.toLowerCase();
  if (party?.landlord?.toLowerCase() === a) return "임대인";
  if (party?.tenant?.toLowerCase() === a) return "임차인";
  for (const [k, v] of Object.entries(dep?.roles ?? {})) if (v.toLowerCase() === a) return ROLE_NAMES[k] ?? k;
  for (const [k, v] of Object.entries(demo ?? {})) if (v.toLowerCase() === a) return ({ tenant: "데모 임차인", landlord: "데모 임대인", broker: "공인중개사", hug: "HUG" } as Record<string, string>)[k] ?? k;
  return null;
}
