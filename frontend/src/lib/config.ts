import { foundry, sepolia } from "wagmi/chains";

export const API_URL: string = (import.meta.env.VITE_API_URL as string | undefined) ?? "http://localhost:8000";
export const CHAIN_ID: number = Number((import.meta.env.VITE_CHAIN_ID as string | undefined) ?? 31337);
export const RPC_URL: string | undefined = (import.meta.env.VITE_RPC_URL as string | undefined) || undefined;
export const CHAIN = CHAIN_ID === sepolia.id ? sepolia : foundry;
export const EXPLORER: string | undefined = CHAIN_ID === sepolia.id ? "https://sepolia.etherscan.io" : undefined;
