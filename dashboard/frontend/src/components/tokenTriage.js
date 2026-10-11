const VALID_STATUSES = new Set(["available", "disabled", "unavailable"]);

export function normalizeTokenTriage(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return {
      status: "unavailable",
      reason: "artifact_not_available",
      transferEventCount: null,
      positions: [],
      balanceQueries: {},
      priceStates: {},
    };
  }

  if (!VALID_STATUSES.has(value.status)) {
    return {
      status: "unavailable",
      reason: "invalid_status",
      transferEventCount: null,
      positions: [],
      balanceQueries: {},
      priceStates: {},
    };
  }

  if (
    value.status === "available" &&
    (!Array.isArray(value.positions) ||
      !Array.isArray(value.fetches) ||
      value.fetches.length === 0 ||
      !Number.isInteger(value.transfer_event_count) ||
      value.transfer_event_count < 0)
  ) {
    return {
      status: "unavailable",
      reason: "malformed_artifact",
      transferEventCount: null,
      positions: [],
      balanceQueries: {},
      priceStates: {},
    };
  }

  return {
    ...value,
    transferEventCount: value.transfer_event_count ?? null,
    coverageStatus: value.coverage_status || "unknown",
    positions: Array.isArray(value.positions) ? value.positions : [],
    fetches: Array.isArray(value.fetches) ? value.fetches : [],
    balanceQueries: value.balance_queries || {},
    priceStates: value.price_states || {},
  };
}
