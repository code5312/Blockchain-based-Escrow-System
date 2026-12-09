import { createConfig, http } from "wagmi";
import { foundry, sepolia } from "wagmi/chains";
import { injected } from "wagmi/connectors";
import { CHAIN_ID, RPC_URL } from "./config";

export const wagmiConfig = createConfig({
  chains: [foundry, sepolia],
  connectors: [injected()],
  transports: {
    [foundry.id]: http(CHAIN_ID === foundry.id ? RPC_URL : undefined),
    [sepolia.id]: http(CHAIN_ID === sepolia.id ? RPC_URL : undefined),
  },
});
