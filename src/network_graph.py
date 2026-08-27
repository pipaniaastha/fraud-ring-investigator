"""
Builds the node/edge graph for the interactive network view (FEATURES.md
section 8): nodes = device / IP / card-BIN / merchant entities, edges = a
shared signal the rules engine already found between them. This is a
visualization of decisions already made by src/rules_engine/clustering.py
-- nothing new is inferred or scored here.

Only entities that appear in at least one cluster (flagged or reviewed) are
included, keeping the graph to the "interesting" handful of nodes rather
than all ~1,600 transactions' worth of infrastructure.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass
class GraphNode:
    node_id: str
    node_type: str  # "device" | "ip" | "card_bin" | "merchant"
    label: str


@dataclass
class GraphEdge:
    source: str
    target: str
    subtype: str
    cluster_id: str
    weight: int  # txn_count or distinct_customers -- for edge thickness in the UI


def _device_node_id(device_id: str) -> str:
    return f"device:{device_id}"


def _ip_node_id(ip: str) -> str:
    return f"ip:{ip}"


def _bin_node_id(card_bin: str) -> str:
    return f"bin:{card_bin}"


def _merchant_node_id(merchant_id: str) -> str:
    return f"merchant:{merchant_id}"


def _merchant_ids_for(transactions: pd.DataFrame, txn_ids: list) -> list:
    sub = transactions[transactions["txn_id"].isin(txn_ids)]
    return sorted(sub["merchant_id"].dropna().unique().tolist())


def build_graph(result: dict) -> tuple[list[GraphNode], list[GraphEdge]]:
    transactions = result["transactions"]
    nodes: dict[str, GraphNode] = {}
    edges: list[GraphEdge] = []

    def add_node(node_id: str, node_type: str, label: str) -> None:
        nodes.setdefault(node_id, GraphNode(node_id, node_type, label))

    # device+IP clusters: device_ip_ring, card_testing_device_ip, slow_burn_ring, device_ip_cluster_other
    device_ip = result.get("device_ip_clusters")
    if device_ip is not None and not device_ip.empty:
        for _, cluster in device_ip.iterrows():
            device_node = _device_node_id(cluster["device_id"])
            ip_node = _ip_node_id(cluster["ip_address"])
            add_node(device_node, "device", str(cluster["device_id"]))
            add_node(ip_node, "ip", str(cluster["ip_address"]))
            edges.append(GraphEdge(device_node, ip_node, cluster["subtype"], cluster["cluster_id"], int(cluster["txn_count"])))
            for merchant_id in _merchant_ids_for(transactions, cluster["txn_ids"]):
                m_node = _merchant_node_id(merchant_id)
                add_node(m_node, "merchant", str(merchant_id))
                edges.append(GraphEdge(device_node, m_node, cluster["subtype"], cluster["cluster_id"], 1))

    # device-only clusters: slow_burn_ring with rotated IP -- no single IP node to anchor,
    # so link the device straight to its merchant(s) instead.
    device_only = result.get("device_only_clusters")
    if device_only is not None and not device_only.empty:
        for _, cluster in device_only.iterrows():
            device_node = _device_node_id(cluster["device_id"])
            add_node(device_node, "device", str(cluster["device_id"]))
            for merchant_id in _merchant_ids_for(transactions, cluster["txn_ids"]):
                m_node = _merchant_node_id(merchant_id)
                add_node(m_node, "merchant", str(merchant_id))
                edges.append(GraphEdge(device_node, m_node, cluster["subtype"], cluster["cluster_id"], int(cluster["txn_count"])))

    # BIN-burst clusters: one card BIN, many distinct devices
    bin_burst = result.get("bin_burst_clusters")
    if bin_burst is not None and not bin_burst.empty:
        for _, cluster in bin_burst.iterrows():
            bin_node = _bin_node_id(cluster["card_bin"])
            add_node(bin_node, "card_bin", str(cluster["card_bin"]))
            member_devices = transactions.loc[
                transactions["txn_id"].isin(cluster["txn_ids"]), "device_id"
            ].dropna().unique()
            for device_id in member_devices:
                device_node = _device_node_id(device_id)
                add_node(device_node, "device", str(device_id))
                edges.append(GraphEdge(bin_node, device_node, cluster["subtype"], cluster["cluster_id"], 1))

    # Geography anomalies: two devices linked by one customer teleporting between them
    geo = result.get("geo_anomalies")
    if geo is not None and not geo.empty:
        for _, cluster in geo.iterrows():
            member_devices = transactions.loc[
                transactions["txn_id"].isin(cluster["txn_ids"]), "device_id"
            ].dropna().unique()
            if len(member_devices) == 2:
                d1, d2 = (_device_node_id(d) for d in member_devices)
                add_node(d1, "device", str(member_devices[0]))
                add_node(d2, "device", str(member_devices[1]))
                edges.append(GraphEdge(d1, d2, cluster["subtype"], cluster["cluster_id"], 1))

    # IP-only groups: reviewed and explicitly NOT flagged as a ring (shared network, distinct devices)
    ip_only = result.get("ip_only_reviewed")
    if ip_only is not None and not ip_only.empty:
        for _, cluster in ip_only.iterrows():
            ip_node = _ip_node_id(cluster["ip_address"])
            add_node(ip_node, "ip", str(cluster["ip_address"]))
            member_devices = transactions.loc[
                transactions["txn_id"].isin(cluster["txn_ids"]), "device_id"
            ].dropna().unique()
            for device_id in member_devices:
                device_node = _device_node_id(device_id)
                add_node(device_node, "device", str(device_id))
                edges.append(GraphEdge(ip_node, device_node, "ip_only_reviewed_not_flagged", cluster["cluster_id"], 1))

    return list(nodes.values()), edges
