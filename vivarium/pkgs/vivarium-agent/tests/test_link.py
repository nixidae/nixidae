"""`vivarium_agent.link`: the link model and the tc commands it makes, with no guest."""

from __future__ import annotations

import json
from dataclasses import fields
from pathlib import Path

import pytest
from vivarium_agent.link import CONDITIONS, Direction, Link, LinkError, Netdev, Side, applying, clearing, main, netdevs

# Shared with tests/link-refusals, which holds the Nix type to the same cases.
VALUES = json.loads((Path(__file__).parent / "link_values.json").read_text())


@pytest.mark.parametrize("case", VALUES, ids=lambda case: f"{case['field']}={case['value']!r}")
def test_a_value_is_taken_as_the_nix_type_takes_it(case: dict[str, object]) -> None:
    data = {str(case["field"]): case["value"]}
    if case["ok"]:
        Link.from_json(data)
        Link.from_json({"send": data})
    else:
        with pytest.raises(LinkError):
            Link.from_json(data)
        with pytest.raises(LinkError):
            Link.from_json({"receive": data})


def test_the_condition_table_names_each_field_of_a_direction() -> None:
    assert set(CONDITIONS) == {one.name for one in fields(Direction)}
    assert set(CONDITIONS) <= {one.name for one in fields(Link)}


def test_a_direction_takes_its_own_value_over_the_one_for_both() -> None:
    link = Link(rate="20mbit", delay="10ms", send=Direction(rate="5mbit"))
    assert link.towards(Side.SEND) == Direction(delay="10ms", rate="5mbit")
    assert link.towards(Side.RECEIVE) == Direction(delay="10ms", rate="20mbit")


def test_jitter_needs_a_delay_in_its_own_direction() -> None:
    Link(jitter="5ms", receive=Direction(delay="10ms"), send=Direction(delay="1ms"))
    with pytest.raises(LinkError, match="send has none"):
        Link(send=Direction(jitter="5ms"), receive=Direction(delay="10ms"))


def test_unknown_fields_are_refused() -> None:
    with pytest.raises(LinkError, match="no latency"):
        Link.from_json({"latency": "5ms"})
    with pytest.raises(LinkError, match="no speed"):
        Link.from_json({"send": {"speed": "5mbit"}})


def test_swapped_trades_the_directions() -> None:
    link = Link(delay="1ms", send=Direction(delay="10ms"), receive=Direction(delay="30ms"))
    assert link.swapped().towards(Side.SEND).delay == "30ms"
    assert link.swapped().towards(Side.RECEIVE).delay == "10ms"
    assert link.swapped().swapped() == link


def test_nix_json_round_trips() -> None:
    nix = {
        "delay": "10ms",
        "jitter": None,
        "loss": None,
        "rate": None,
        "send": {"delay": None, "jitter": None, "loss": None, "rate": "5mbit"},
        "receive": {"delay": None, "jitter": None, "loss": None, "rate": None},
        "buffer": "100ms",
        "limit": 100000,
    }
    link = Link.from_json(nix)
    assert link.to_json() == nix
    assert Link.from_json(link.to_json()) == link


DEV = Netdev(name="vec1", nic=1, mtu=1500, link=Link())


def test_an_empty_link_adds_nothing() -> None:
    assert not Link().shapes
    assert applying(DEV, Link()) == []


def test_send_only_shapes_the_device_and_makes_no_ifb() -> None:
    out = applying(DEV, Link(send=Direction(delay="10ms", rate="5mbit")))
    assert out == [
        ["tc", "qdisc", "add", "dev", "vec1", "root", "handle", "1:", "netem", "delay", "10ms", "limit", "100000"],
        [
            "tc",
            "qdisc",
            "add",
            "dev",
            "vec1",
            "parent",
            "1:1",
            "handle",
            "2:",
            "tbf",
            "rate",
            "5mbit",
            "burst",
            "1514",
            "latency",
            "100ms",
        ],
    ]


def test_receive_goes_through_the_ifb_device() -> None:
    out = applying(DEV, Link(receive=Direction(delay="30ms", jitter="2ms", loss="1%"), limit=50))
    assert out == [
        ["ip", "link", "add", "ifb-n1", "mtu", "1500", "type", "ifb"],
        ["ip", "link", "set", "ifb-n1", "up"],
        [
            "tc",
            "qdisc",
            "add",
            "dev",
            "ifb-n1",
            "root",
            "handle",
            "1:",
            "netem",
            "delay",
            "30ms",
            "2ms",
            "loss",
            "1%",
            "limit",
            "50",
        ],
        ["tc", "qdisc", "add", "dev", "vec1", "handle", "ffff:", "ingress"],
        [
            "tc",
            "filter",
            "add",
            "dev",
            "vec1",
            "parent",
            "ffff:",
            "matchall",
            "action",
            "mirred",
            "egress",
            "redirect",
            "dev",
            "ifb-n1",
        ],
    ]


def test_clearing_removes_what_applying_adds() -> None:
    assert clearing(DEV) == [
        ["tc", "qdisc", "del", "dev", "vec1", "ingress"],
        ["tc", "qdisc", "del", "dev", "vec1", "root"],
        ["ip", "link", "del", "ifb-n1"],
    ]


def test_netdevs_reads_the_file_nix_writes() -> None:
    read = netdevs({"vec0": {"nic": 0, "mtu": 65520, "link": {"delay": "5ms"}}})
    assert read == {"vec0": Netdev(name="vec0", nic=0, mtu=65520, link=Link(delay="5ms"))}


def test_the_cli_refuses_an_unknown_device_and_a_bad_link(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    file = tmp_path / "netdevs.json"
    file.write_text(json.dumps({"vec0": {"nic": 0, "mtu": 1500, "link": {}}}))
    assert main(["--netdevs", str(file), "apply", "vec9"]) == 1
    assert "no device 'vec9' here; have vec0" in capsys.readouterr().err
    assert main(["--netdevs", str(file), "apply", "vec0", "--link", '{"delay": "fast"}']) == 1
    assert "delay 'fast'" in capsys.readouterr().err
