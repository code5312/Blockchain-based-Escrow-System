import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { HashRouter, Route, Routes } from "react-router-dom";
import { WagmiProvider } from "wagmi";
import { api, type Deployment } from "./lib/api";
import { DeploymentContext, usePoll } from "./lib/hooks";
import { wagmiConfig } from "./lib/wagmi";
import { Layout } from "./components/Layout";
import { Admin } from "./pages/Admin";
import { Demo } from "./pages/Demo";
import { EscrowDetail } from "./pages/EscrowDetail";
import { Escrows } from "./pages/Escrows";
import { Home } from "./pages/Home";
import { NewContract } from "./pages/NewContract";
import { Notifications } from "./pages/Notifications";
import { Verify } from "./pages/Verify";

const queryClient = new QueryClient();

function Shell() {
  const c = usePoll(() => api.chain().then((r) => r.deployment as Deployment), null);
  return (
    <DeploymentContext.Provider value={{ deployment: c.data, error: c.error }}>
      <HashRouter>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<Home />} />
            <Route path="demo" element={<Demo />} />
            <Route path="escrows" element={<Escrows />} />
            <Route path="escrows/:address" element={<EscrowDetail />} />
            <Route path="new" element={<NewContract />} />
            <Route path="verify" element={<Verify />} />
            <Route path="notifications" element={<Notifications />} />
            <Route path="admin" element={<Admin />} />
            <Route path="*" element={<p>페이지를 찾을 수 없습니다.</p>} />
          </Route>
        </Routes>
      </HashRouter>
    </DeploymentContext.Provider>
  );
}

export default function App() {
  return (
    <WagmiProvider config={wagmiConfig}>
      <QueryClientProvider client={queryClient}>
        <Shell />
      </QueryClientProvider>
    </WagmiProvider>
  );
}
