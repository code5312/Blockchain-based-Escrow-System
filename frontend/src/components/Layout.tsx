import { useEffect, useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { useConnect, useConnection, useDisconnect, useSwitchChain } from "wagmi";
import { api } from "../lib/api";
import { CHAIN, CHAIN_ID } from "../lib/config";
import { roleLabel, useDeployment } from "../lib/hooks";
import { shortAddr } from "../lib/format";
import { Alert } from "./ui";

function ConnectButton() {
  const { address, chainId, isConnected } = useConnection();
  const { connectors, connect, isPending, error } = useConnect();
  const { disconnect } = useDisconnect();
  const { switchChain } = useSwitchChain();
  const { deployment } = useDeployment();
  const hasWallet = typeof window !== "undefined" && "ethereum" in window;

  if (!isConnected)
    return (
      <div className="row">
        <button className="ghost sm" disabled={isPending || !hasWallet} onClick={() => connect({ connector: connectors[0], chainId: CHAIN_ID })}>
          {hasWallet ? "지갑 연결" : "브라우저 지갑 없음"}
        </button>
        {error && <span className="small" style={{ color: "var(--bad)" }}>{error.message.slice(0, 60)}</span>}
      </div>
    );
  const wrong = chainId !== CHAIN_ID;
  return (
    <div className="row">
      <span className="small mono">{shortAddr(address)}</span>
      {roleLabel(address, deployment) && <span className="badge b-info">{roleLabel(address, deployment)}</span>}
      {wrong && <button className="sm danger" onClick={() => switchChain({ chainId: CHAIN_ID })}>{CHAIN.name} 로 전환</button>}
      <button className="ghost sm" onClick={() => disconnect()}>해제</button>
    </div>
  );
}

/** 연결된 지갑의 새 알림 수(마지막으로 본 id 이후) */
function useUnread(address?: string): number {
  const [n, setN] = useState(0);
  useEffect(() => {
    if (!address) return setN(0);
    const key = `safejeonse.seen.${address.toLowerCase()}`;
    const tick = () => api.notifications(address, Number(localStorage.getItem(key) ?? 0)).then((r) => setN(r.notifications.length)).catch(() => undefined);
    void tick();
    const t = setInterval(tick, 5000);
    return () => clearInterval(t);
  }, [address]);
  return n;
}

export function Layout() {
  const { address } = useConnection();
  const unread = useUnread(address);
  const { error } = useDeployment();
  return (
    <>
      <div className="banner">
        <b>데모 — 실제 보증·금융 서비스가 아닙니다.</b> 테스트넷에서 동작하며 기관(등기소·국세청·주민센터·HUG·은행)은 모두 가상(mock)입니다. 실제 개인정보·자금을 입력하지 마세요.
      </div>
      <header className="top">
        <div className="top-in">
          <NavLink to="/" className="logo">Safe<span>Jeonse</span></NavLink>
          <nav>
            <NavLink to="/demo">시나리오 데모</NavLink>
            <NavLink to="/escrows">계약</NavLink>
            <NavLink to="/new">계약 생성(중개사)</NavLink>
            <NavLink to="/verify">공개 검증</NavLink>
            <NavLink to="/notifications">알림{unread > 0 && <span className="dot">{unread}</span>}</NavLink>
            <NavLink to="/admin">기관 시뮬레이터</NavLink>
          </nav>
          <ConnectButton />
        </div>
      </header>
      <main>
        {error && <Alert tone="bad">백엔드에 연결할 수 없습니다: {error}</Alert>}
        <Outlet />
      </main>
    </>
  );
}
