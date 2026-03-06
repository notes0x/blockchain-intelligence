import pandas as pd

# 1. Token distribution
erc20 = pd.read_csv("output_0xd8bC7E_erc20.csv")
print("=== TOKENS RECEIVED — UNIQUE SENDER COUNT ===")
print(erc20.groupby("tokenSymbol")["from"].nunique().sort_values(ascending=False))

print("\n=== TOKEN TRANSFER DIRECTIONS ===")
print(erc20.groupby(["tokenSymbol", "direction"]).size())

# 2. Internal transactions
print("\n=== INTERNAL TRANSACTIONS ===")
internal = pd.read_csv("output_0xd8bC7E_internal.csv")
print(internal[["timeStamp", "from", "to", "value_eth", "direction"]].to_string())
