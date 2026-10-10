export function formatEthAmount(value, weiValue, minimumFractionDigits = 5) {
  if ((value === null || value === undefined) && weiValue == null) return null;
  if (weiValue !== null && weiValue !== undefined) {
    try {
      const wei = BigInt(weiValue);
      const negative = wei < 0n;
      const absoluteWei = negative ? -wei : wei;
      const whole = absoluteWei / 1000000000000000000n;
      let fraction = (absoluteWei % 1000000000000000000n)
        .toString()
        .padStart(18, "0")
        .replace(/0+$/, "");
      fraction = fraction.padEnd(minimumFractionDigits, "0");
      return `${negative ? "-" : ""}${whole.toString()}${fraction ? `.${fraction}` : ""}`;
    } catch {
      // Legacy payloads may not contain an integer wei string.
    }
  }

  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return null;
  }
  const eth = Number(value).toLocaleString(undefined, {
    useGrouping: false,
    minimumFractionDigits,
    maximumFractionDigits: 18,
  });
  return eth;
}

export function formatBalanceSheetAmount(
  value,
  usdValue,
  token = "ETH",
  weiValue,
) {
  const eth = formatEthAmount(value, weiValue);
  if (eth === null) return null;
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
  if (balanceSheet.usd_valuation_basis) {
    fields["USD Valuation Basis"] = balanceSheet.usd_valuation_basis;
  }
  if (balanceSheet.usd_valuation_status) {
    fields["USD Valuation Status"] = balanceSheet.usd_valuation_status;
  }
  if (balanceSheet.usd_valuation_timestamp) {
    fields["USD Valuation Timestamp"] = balanceSheet.usd_valuation_timestamp;
  }
  if (balanceSheet.residual_scope_note) {
    fields["Residual Scope"] = balanceSheet.residual_scope_note;
  }
  if (balanceSheet.asset_scope_note) {
    fields["Asset Scope"] = balanceSheet.asset_scope_note;
  }
  if (
    balanceSheet.labeled_recipient_addresses !== undefined
    && balanceSheet.labeled_recipient_addresses !== null
    && balanceSheet.recipient_addresses_total !== undefined
    && balanceSheet.recipient_addresses_total !== null
  ) {
    const coverage = balanceSheet.recipient_label_coverage_pct;
    fields["Labeled Recipient Addresses"] = coverage === undefined || coverage === null
      ? `${balanceSheet.labeled_recipient_addresses} / ${balanceSheet.recipient_addresses_total}`
      : `${balanceSheet.labeled_recipient_addresses} / ${balanceSheet.recipient_addresses_total} (${Number(coverage).toFixed(1)}%)`;
    if (balanceSheet.recipient_label_coverage_basis) {
      fields["Label Coverage Scope"] = balanceSheet.recipient_label_coverage_basis;
    }
  }
  return fields;
}
