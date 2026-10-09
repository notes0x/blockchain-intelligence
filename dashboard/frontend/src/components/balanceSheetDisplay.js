export function formatBalanceSheetAmount(value, usdValue, token = "ETH") {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return null;
  }

  const eth = Number(value).toFixed(5);
  const usd = usdValue === null || usdValue === undefined
    ? ""
    : `  (~$${Number(usdValue).toLocaleString(undefined, {
      maximumFractionDigits: 0,
    })} USD)`;
  return `${eth}${usd} ${token}`;
}

export function balanceSheetStatusFields(balanceSheet = {}, identity = {}) {
  const coverage = balanceSheet.coverage || {};
  const fields = {
    Status: balanceSheet.status || "partial",
    "Reconciliation Status": balanceSheet.reconciliation_status || "partial",
    "History Range": coverage.start_block === undefined
      ? "unknown (legacy result)"
      : `${coverage.start_block}–${coverage.end_block ?? "unknown"}`,
    "Opening Balance Block": coverage.opening_balance_block ?? "unavailable",
    "Opening Balance Status": coverage.opening_balance_status || "unavailable",
    "End Balance Snapshot Block": coverage.balance_snapshot_block ?? "unavailable",
  };

  if (
    (balanceSheet.current_balance === null
      || balanceSheet.current_balance === undefined)
    && identity.balance_status === "unavailable"
  ) {
    fields["Current Balance Status"] = "unavailable (RPC)";
  }
  if (balanceSheet.provenance?.source) {
    fields.Source = balanceSheet.provenance.source;
  }
  if (balanceSheet.residual_scope_note) {
    fields["Residual Scope"] = balanceSheet.residual_scope_note;
  }
  if (balanceSheet.asset_scope_note) {
    fields["Asset Scope"] = balanceSheet.asset_scope_note;
  }
  return fields;
}
