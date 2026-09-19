/* eslint-disable react-refresh/only-export-components */
import { createContext, useContext, type ReactNode } from "react";
import type { KnowledgeClient } from "./types";

const KnowledgeClientContext = createContext<KnowledgeClient | null>(null);

export function KnowledgeClientProvider({ client, children }: { client: KnowledgeClient; children: ReactNode }) {
  return <KnowledgeClientContext.Provider value={client}>{children}</KnowledgeClientContext.Provider>;
}

export function useKnowledgeClient(): KnowledgeClient {
  const client = useContext(KnowledgeClientContext);
  if (!client) throw new Error("Knowledge client provider is missing.");
  return client;
}
