export function investigationIntent(address, chain) {
  const normalizedChain = typeof chain === "string" ? chain.trim().toLowerCase() : "";
  return {
    address: typeof address === "string" ? address.trim() : "",
    chain: normalizedChain || null,
    autoRun: !!normalizedChain,
  };
}
