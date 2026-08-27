"""
Network Graph -- FEATURES.md section 8.

Nodes = device / IP / card-BIN / merchant entities; edges = a shared signal
the rules engine already found between them (src/network_graph.py builds
this from src/rules_engine/clustering.py's own cluster tables -- nothing
new is inferred here). Runs against data/dev_set.csv; no AI call.
"""

from __future__ import annotations

import sys
from pathlib import Path

import networkx as nx
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from data import load_rules_result  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from src.network_graph import build_graph  # noqa: E402

st.set_page_config(page_title="Network Graph — Fraud Ring Investigator", page_icon="🕸️", layout="wide")

st.title("🕸️ Network Graph")
st.caption(
    "Nodes = device / IP / card-BIN / merchant. Edges = a shared signal the rules engine already found "
    "-- this is a visualization of decisions already made, not a new detection. Against data/dev_set.csv."
)

NODE_COLORS = {"device": "#4C78A8", "ip": "#54A24B", "card_bin": "#E4A83B", "merchant": "#8B6BB7"}
EDGE_COLORS = {
    "device_ip_ring": "#D62728",
    "slow_burn_ring": "#FF7F0E",
    "card_testing_device_ip": "#9E2A2B",
    "card_testing_bin_burst": "#C44E52",
    "geography_anomaly": "#7B3F9E",
    "geography_anomaly_same_device": "#B07AC9",
    "ip_only_reviewed_not_flagged": "#999999",
}

result = load_rules_result()
nodes, edges = build_graph(result)

subtypes = sorted({e.subtype for e in edges})
selected_subtypes = st.multiselect(
    "Edge types to show", options=subtypes, default=subtypes,
    help="ip_only_reviewed_not_flagged is the 'checked, not flagged' shared-network story -- "
    "toggle it off to focus on actual abuse-ring signals.",
)

filtered_edges = [e for e in edges if e.subtype in selected_subtypes]
connected_node_ids = {e.source for e in filtered_edges} | {e.target for e in filtered_edges}
filtered_nodes = [n for n in nodes if n.node_id in connected_node_ids]

st.caption(f"Showing {len(filtered_nodes)} node(s), {len(filtered_edges)} edge(s).")

if not filtered_edges:
    st.info("No edges match the current filter.")
    st.stop()

G = nx.Graph()
for n in filtered_nodes:
    G.add_node(n.node_id, node_type=n.node_type, label=n.label)
for e in filtered_edges:
    G.add_edge(e.source, e.target, subtype=e.subtype, cluster_id=e.cluster_id, weight=e.weight)

pos = nx.spring_layout(G, seed=42, k=0.6)

fig = go.Figure()

# One trace per edge subtype so the legend can toggle whole categories
for subtype in selected_subtypes:
    edge_x, edge_y = [], []
    for e in filtered_edges:
        if e.subtype != subtype:
            continue
        x0, y0 = pos[e.source]
        x1, y1 = pos[e.target]
        edge_x += [x0, x1, None]
        edge_y += [y0, y1, None]
    if not edge_x:
        continue
    fig.add_trace(go.Scatter(
        x=edge_x, y=edge_y, mode="lines",
        line=dict(width=1.5, color=EDGE_COLORS.get(subtype, "#AAAAAA")),
        name=subtype, hoverinfo="none",
        line_shape="linear",
        opacity=0.7 if subtype != "ip_only_reviewed_not_flagged" else 0.4,
    ))

# One trace per node type
for node_type, color in NODE_COLORS.items():
    xs, ys, texts = [], [], []
    for n in filtered_nodes:
        if n.node_type != node_type:
            continue
        x, y = pos[n.node_id]
        xs.append(x)
        ys.append(y)
        texts.append(f"{node_type}: {n.label}")
    if not xs:
        continue
    fig.add_trace(go.Scatter(
        x=xs, y=ys, mode="markers", name=node_type,
        marker=dict(size=14, color=color, line=dict(width=1, color="white")),
        text=texts, hoverinfo="text",
    ))

fig.update_layout(
    showlegend=True,
    xaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
    yaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
    height=650,
    margin=dict(l=10, r=10, t=10, b=10),
    plot_bgcolor="rgba(0,0,0,0)",
)

st.plotly_chart(fig, width="stretch")

st.divider()
st.subheader("Edge subtype legend")
legend_cols = st.columns(len(EDGE_COLORS))
for col, (subtype, color) in zip(legend_cols, EDGE_COLORS.items()):
    with col:
        st.markdown(
            f"<span style='color:{color}'>■</span> `{subtype}`",
            unsafe_allow_html=True,
        )
