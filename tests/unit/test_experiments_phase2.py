"""Unit tests for the pure parts of the Phase 2 experiments 8 to 10 (``tools/experiments/``).

Each test feeds the parser a value with the shape Batfish returned in the recorded runs
(``docs/batfish_notes.md``, "Phase 2 experiments"); no Batfish is needed. The fixtures these
experiments use are checked by ``tests/unit/test_experiments.py`` (T1 plus the declared edits).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from changetwin.schema import load_inventory
from tools.experiments import exp8_root_cause as exp8
from tools.experiments import exp9_impact as exp9
from tools.experiments import exp10_filter_lines as exp10
from tools.experiments.common import FIXTURES_DIR

ROOT = Path(__file__).resolve().parents[2]
T1_INVENTORY = ROOT / "networks" / "T1" / "inventory.json"
EVIDENCE_TRACE = ROOT / "evidence" / "demo" / "case5" / "new" / "reachability" / "R3-SUCCESS.json"
CAP = 50

NULL_TRACE = {
    "disposition": "NULL_ROUTED",
    "hops": [
        {
            "node": {"id": "node-acc", "name": "acc"},
            "steps": [
                {"type": "EnterInputInterface", "action": "RECEIVED", "detail": {}},
                {
                    "type": "Routing",
                    "action": "FORWARDED",
                    "detail": {
                        "routes": [
                            {
                                "protocol": "static",
                                "network": "0.0.0.0/0",
                                "nextHop": {"type": "ip", "ip": "10.1.255.9"},
                            }
                        ]
                    },
                },
            ],
        },
        {
            "node": "core",
            "steps": [
                {
                    "type": "Routing",
                    "action": "NULL_ROUTED",
                    "detail": {
                        "routes": [
                            {
                                "protocol": "static",
                                "network": "10.1.200.0/24",
                                "nextHop": {"type": "discard"},
                            }
                        ]
                    },
                },
            ],
        },
    ],
}

DENY_TRACE = {
    "disposition": "DENIED_IN",
    "hops": [
        {
            "node": {"name": "edge"},
            "steps": [
                {"type": "EnterInputInterface", "action": "RECEIVED"},
                {
                    "type": "Filter",
                    "action": "DENIED",
                    "detail": {
                        "filter": "GUEST_IN",
                        "type": "INGRESS_FILTER",
                        "inputInterface": "GigabitEthernet0/1",
                    },
                },
            ],
        }
    ],
}


# ------------------------------------------------------------------ experiment 8


def test_filter_steps_read_name_type_and_interface() -> None:
    assert exp8.filter_steps(DENY_TRACE) == [
        exp8.FilterStep("edge", "DENIED", "GUEST_IN", "INGRESS_FILTER", "GigabitEthernet0/1")
    ]
    assert exp8.filter_steps(NULL_TRACE) == []


def test_route_steps_and_hop_summary() -> None:
    steps = exp8.route_steps(NULL_TRACE)
    assert steps == [
        exp8.RouteStep("acc", "FORWARDED", (("static", "0.0.0.0/0", "ip 10.1.255.9"),)),
        exp8.RouteStep("core", "NULL_ROUTED", (("static", "10.1.200.0/24", "discard"),)),
    ]
    assert exp8.hop_summary(NULL_TRACE) == [
        "acc: RECEIVED FORWARDED[static 0.0.0.0/0 via ip 10.1.255.9]",
        "core: NULL_ROUTED[static 10.1.200.0/24 via discard]",
    ]
    assert exp8.hop_summary(DENY_TRACE) == ["edge: RECEIVED DENIED(GUEST_IN INGRESS_FILTER)"]


def test_hop_summary_on_saved_evidence() -> None:
    answer = json.loads(EVIDENCE_TRACE.read_text(encoding="utf-8"))
    (row,) = answer["answerElements"][0]["rows"]
    assert exp8.flow_text(row["Flow"]) == (
        "acc[GigabitEthernet0/1] 10.1.20.0:49152->10.1.201.53:53 UDP"
    )
    summary = exp8.hop_summary(row["Traces"][0])
    assert summary[1] == (
        "core: RECEIVED FORWARDED[static 10.1.201.0/24 via ip 10.1.255.6] TRANSMITTED"
    )
    assert summary[2].endswith("DELIVERED_TO_SUBNET")


def test_next_hop_without_next_hop_object() -> None:
    trace = {
        "hops": [
            {
                "node": None,
                "steps": [
                    {
                        "type": "Routing",
                        "action": "FORWARDED",
                        "detail": {"routes": [{"protocol": "static", "nextHopIp": "1.2.3.4"}]},
                    },
                    {
                        "type": "Routing",
                        "action": "FORWARDED",
                        "detail": {"routes": [{"protocol": "x", "nextHop": {"type": "weird"}}]},
                    },
                ],
            }
        ]
    }
    steps = exp8.route_steps(trace)
    assert steps[0] == exp8.RouteStep("", "FORWARDED", (("static", "", "1.2.3.4"),))
    assert steps[1].routes == (("x", "", "weird"),)


def test_parting_node() -> None:
    old = exp8.route_steps(
        {
            "hops": [
                {"node": "acc", "steps": NULL_TRACE["hops"][0]["steps"]},  # type: ignore[index]
                {
                    "node": "core",
                    "steps": [
                        {
                            "type": "Routing",
                            "action": "FORWARDED",
                            "detail": {
                                "routes": [
                                    {
                                        "protocol": "static",
                                        "network": "10.1.200.0/24",
                                        "nextHop": {"type": "ip", "ip": "10.1.255.6"},
                                    }
                                ]
                            },
                        }
                    ],
                },
            ]
        }
    )
    new = exp8.route_steps(NULL_TRACE)
    parted = exp8.parting_node(old, new)
    assert parted is not None
    assert parted.node == "core"
    assert parted.routes[0][1] == "10.1.200.0/24"
    assert exp8.parting_node(new, new) is None
    assert exp8.parting_node(old, old[:1]) == old[1]


def test_exp8_cases_use_committed_fixtures() -> None:
    for case in exp8.CASES:
        assert (FIXTURES_DIR / case.fixture / "configs").is_dir(), case


# ------------------------------------------------------------------ experiment 9


def test_zone_bounds_from_t1_inventory() -> None:
    inventory = load_inventory(T1_INVENTORY)
    joint, per_zone = exp9.zone_bounds(inventory)
    assert joint.name == "joint"
    assert joint.start.split(",")[0] == "@enter(edge[GigabitEthernet0/1])"
    assert joint.src_ips == joint.dst_ips
    assert [b.name for b in per_zone] == [z.name for z in inventory.zones]
    assert per_zone[0].src_ips == "10.1.10.0/24"
    assert all(b.dst_ips == joint.dst_ips for b in per_zone)


def test_zone_of() -> None:
    inventory = load_inventory(T1_INVENTORY)
    assert exp9.zone_of("10.1.10.0", inventory) == "guest"
    assert exp9.zone_of("203.0.113.0", inventory) == "internet"
    assert exp9.zone_of("10.1.250.1", inventory) is None


@pytest.mark.parametrize(
    ("new", "old", "expected"),
    [
        (["DELIVERED_TO_SUBNET"], ["DENIED_IN"], "newly_allowed"),
        (["DENIED_IN"], ["EXITS_NETWORK"], "newly_blocked"),
        (["NULL_ROUTED"], ["LOOP"], "changed"),
        (["ACCEPTED"], ["DELIVERED_TO_SUBNET"], "changed"),
    ],
)
def test_direction(new: list[str], old: list[str], expected: str) -> None:
    assert exp9.direction(new, old) == expected


def _row(src: str, dst: str, port: int | None = 443) -> dict[str, object]:
    return {
        "Flow": {
            "srcIp": src,
            "dstIp": dst,
            "ipProtocol": "TCP",
            "dstPort": port,
            "ingressNode": "edge",
            "ingressInterface": "GigabitEthernet0/1",
        },
        "Snapshot_Traces": [{"disposition": "DELIVERED_TO_SUBNET"}],
        "Reference_Traces": [{"disposition": "DENIED_IN"}, {"disposition": "DENIED_IN"}],
    }


def test_impact_rows_describe_each_row() -> None:
    inventory = load_inventory(T1_INVENTORY)
    (row,) = exp9.impact_rows([_row("10.1.10.0", "10.1.200.10")], inventory)
    assert row == exp9.ImpactRow(
        "guest",
        "payroll",
        "newly_allowed",
        "edge[GigabitEthernet0/1]",
        "10.1.10.0",
        "10.1.200.10",
        "TCP",
        443,
        ("DELIVERED_TO_SUBNET",),
        ("DENIED_IN",),
    )


def test_cap_rows_sorts_and_cuts() -> None:
    inventory = load_inventory(T1_INVENTORY)
    raw = [_row(f"10.1.10.{i % 250}", "10.1.200.10", port=i) for i in range(120)]
    raw.append(_row("10.1.30.1", "10.1.250.1", port=None))
    rows = exp9.impact_rows(list(reversed(raw)), inventory)
    kept, found = exp9.cap_rows(rows)
    assert found == len(raw)
    assert len(kept) == CAP
    assert kept == sorted(kept, key=exp9._sort_key)
    assert kept[0].src_ip == "10.1.10.0"
    shuffled, _ = exp9.cap_rows(list(reversed(rows)))
    assert shuffled == kept
    small, count = exp9.cap_rows(rows[:3], limit=CAP)
    assert (len(small), count) == (3, 3)


# ------------------------------------------------------------------ experiment 10


def test_unreachable_lines_reads_recorded_row() -> None:
    raw = {
        "Sources": ["edge: GUEST_IN"],
        "Unreachable_Line_Action": "PERMIT",
        "Unreachable_Line": "15 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443",
        "Blocking_Lines": ["10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255"],
        "Different_Action": True,
        "Reason": "BLOCKING_LINES",
        "Additional_Info": None,
    }
    assert exp10.unreachable_lines([raw]) == [
        exp10.UnreachableLine(
            ("edge: GUEST_IN",),
            "15 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443",
            "PERMIT",
            ("10 deny ip 10.1.10.0 0.0.0.255 10.0.0.0 0.255.255.255",),
            True,
            "BLOCKING_LINES",
            "",
        )
    ]


def test_unreachable_lines_tolerates_missing_columns() -> None:
    (line,) = exp10.unreachable_lines([{"Sources": "edge: X", "Different_Action": "yes"}])
    assert line.sources == ("edge: X",)
    assert line.blocking == ()
    assert line.different_action is None
    assert line.line == ""


def test_exp10_snapshots_exist() -> None:
    for _, folder in exp10.SNAPSHOTS:
        assert (folder / "configs").is_dir()
