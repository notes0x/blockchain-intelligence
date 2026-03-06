import pandas as pd

edges = pd.read_csv("trace_0xd8bC7E_backward.csv")
print(edges.head(20))

target = "0xd8bc7ea538c2e9f178a18cc148892ae914a55d08"
direct_funders = edges[edges["to"] == target]["from"].unique()
print(f"\nDirect funders of target ({len(direct_funders)}):")
for addr in direct_funders:
    print(f"  {addr}")
