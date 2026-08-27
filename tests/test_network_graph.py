"""
Tests for the network graph builder (FEATURES.md section 8). Run against
the real data/dev_set.csv (free, deterministic layer only) plus a couple
of synthetic-cluster checks for edge shape.
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.network_graph import build_graph  # noqa: E402
from src.rules_engine.pipeline import run_pipeline  # noqa: E402

DEV_SET = Path(__file__).resolve().parents[1] / "data" / "dev_set.csv"


@pytest.fixture(scope="module")
def result():
    return run_pipeline(str(DEV_SET))


def test_builds_a_nonempty_graph_from_real_data(result):
    nodes, edges = build_graph(result)
    assert len(nodes) > 0
    assert len(edges) > 0


def test_node_types_are_only_the_documented_four(result):
    nodes, _edges = build_graph(result)
    assert {n.node_type for n in nodes} <= {"device", "ip", "card_bin", "merchant"}


def test_every_edge_endpoint_is_a_known_node(result):
    nodes, edges = build_graph(result)
    node_ids = {n.node_id for n in nodes}
    for e in edges:
        assert e.source in node_ids
        assert e.target in node_ids


def test_no_duplicate_node_ids(result):
    nodes, _edges = build_graph(result)
    node_ids = [n.node_id for n in nodes]
    assert len(node_ids) == len(set(node_ids))


def test_device_ip_ring_produces_a_device_ip_edge():
    transactions = pd.DataFrame([
        {"txn_id": "t1", "merchant_id": "m_1", "device_id": "dev_a", "ip_address": "1.2.3.4"},
        {"txn_id": "t2", "merchant_id": "m_1", "device_id": "dev_a", "ip_address": "1.2.3.4"},
    ])
    device_ip_clusters = pd.DataFrame([{
        "cluster_id": "cl_1", "subtype": "device_ip_ring", "device_id": "dev_a", "ip_address": "1.2.3.4",
        "txn_ids": ["t1", "t2"], "txn_count": 2,
    }])
    empty = pd.DataFrame(columns=["cluster_id", "txn_ids", "subtype"])
    result = {
        "transactions": transactions, "device_ip_clusters": device_ip_clusters,
        "device_only_clusters": empty, "bin_burst_clusters": empty,
        "geo_anomalies": empty, "ip_only_reviewed": empty,
    }
    nodes, edges = build_graph(result)
    node_types = {n.node_id: n.node_type for n in nodes}
    assert node_types["device:dev_a"] == "device"
    assert node_types["ip:1.2.3.4"] == "ip"
    assert node_types["merchant:m_1"] == "merchant"

    subtypes = {e.subtype for e in edges}
    assert "device_ip_ring" in subtypes
    device_ip_edges = [e for e in edges if e.source == "device:dev_a" and e.target == "ip:1.2.3.4"]
    assert len(device_ip_edges) == 1
    assert device_ip_edges[0].weight == 2


def test_bin_burst_connects_bin_to_each_distinct_device():
    transactions = pd.DataFrame([
        {"txn_id": "t1", "merchant_id": "m_1", "device_id": "dev_a", "ip_address": "1.1.1.1"},
        {"txn_id": "t2", "merchant_id": "m_1", "device_id": "dev_b", "ip_address": "2.2.2.2"},
    ])
    bin_burst_clusters = pd.DataFrame([{
        "cluster_id": "bin_1", "subtype": "card_testing_bin_burst", "card_bin": "402312",
        "txn_ids": ["t1", "t2"], "txn_count": 2,
    }])
    empty = pd.DataFrame(columns=["cluster_id", "txn_ids", "subtype"])
    result = {
        "transactions": transactions, "device_ip_clusters": empty,
        "device_only_clusters": empty, "bin_burst_clusters": bin_burst_clusters,
        "geo_anomalies": empty, "ip_only_reviewed": empty,
    }
    nodes, edges = build_graph(result)
    node_ids = {n.node_id for n in nodes}
    assert "bin:402312" in node_ids
    assert "device:dev_a" in node_ids
    assert "device:dev_b" in node_ids
    bin_edges = [e for e in edges if e.source == "bin:402312"]
    assert {e.target for e in bin_edges} == {"device:dev_a", "device:dev_b"}


def test_ip_only_reviewed_edges_use_the_distinct_subtype_label():
    transactions = pd.DataFrame([
        {"txn_id": "t1", "merchant_id": "m_1", "device_id": "dev_a", "ip_address": "9.9.9.9"},
        {"txn_id": "t2", "merchant_id": "m_1", "device_id": "dev_b", "ip_address": "9.9.9.9"},
    ])
    ip_only = pd.DataFrame([{
        "cluster_id": "ipinfo_1", "ip_address": "9.9.9.9", "txn_ids": ["t1", "t2"],
        "txn_count": 2, "distinct_customers": 2, "distinct_devices": 2,
    }])
    empty = pd.DataFrame(columns=["cluster_id", "txn_ids", "subtype"])
    result = {
        "transactions": transactions, "device_ip_clusters": empty,
        "device_only_clusters": empty, "bin_burst_clusters": empty,
        "geo_anomalies": empty, "ip_only_reviewed": ip_only,
    }
    nodes, edges = build_graph(result)
    assert all(e.subtype == "ip_only_reviewed_not_flagged" for e in edges)
    assert {e.target for e in edges} == {"device:dev_a", "device:dev_b"}
