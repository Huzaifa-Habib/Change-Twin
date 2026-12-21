"""Unit tests for ``tools/evidence.py`` (no Batfish needed).

The Batfish answers used here are canned dicts written for the tests, shaped like a pybatfish answer
(``answerElements[0].rows``). They exercise the masking, the hash manifest, the summary and the
file handling only, and make no claim about what Batfish returns; the real answers are produced
by ``tests/integration/test_evidence.py`` and saved under ``evidence/demo/``.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import re
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tools import evidence as ev
from tools.experiments.common import RuleFlow

REPO_ROOT = Path(__file__).resolve().parents[2]
CASES = REPO_ROOT / "cases"
EVIDENCE = REPO_ROOT / "evidence"
DEMO_CASES = ("case1", "case2", "case3", "case4", "case5")
NO_ANSWER_FILES = 40  # 2 snapshots x (5 tables + 6 rules x 2 actions) + 6 differential answers

# ------------------------------------------------------------------ masking: known lines


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("enable secret 5 $1$abcd$xyz", "enable secret 5 <masked>"),
        ("enable password cisco", "enable password <masked>"),
        (
            "username admin privilege 15 password 0 Lab-Pass1",
            "username admin privilege 15 password 0 <masked>",
        ),
        ("username ops secret 9 $9$abc", "username ops secret 9 <masked>"),
        (" password 7 0822455D0A16", " password 7 <masked>"),
        ("snmp-server community public RO", "snmp-server community <masked> RO"),
        ("snmp-server community s3cr3t RW 10", "snmp-server community <masked> RW 10"),
        ("snmp-server host 192.0.2.9 public", "snmp-server host 192.0.2.9 <masked>"),
        ("snmp-server host 192.0.2.9 traps public", "snmp-server host 192.0.2.9 traps <masked>"),
        (
            "snmp-server host 192.0.2.9 version 2c public",
            "snmp-server host 192.0.2.9 version 2c <masked>",
        ),
        (
            "snmp-server host 192.0.2.9 informs version 3 auth v3user",
            "snmp-server host 192.0.2.9 informs version 3 auth <masked>",
        ),
        (" ip ospf authentication-key 7 0822", " ip ospf authentication-key 7 <masked>"),
        (
            " ip ospf message-digest-key 1 md5 7 0822455D",
            " ip ospf message-digest-key 1 md5 7 <masked>",
        ),
        ("  key-string 7 0822455D0A16", "  key-string 7 <masked>"),
        ("tacacs-server key 7 0822455D", "tacacs-server key 7 <masked>"),
        ("radius-server key SharedKey", "radius-server key <masked>"),
        (" key 7 0822455D0A16", " key 7 <masked>"),
        ("password 7", "password <masked>"),
        ("  password   7   foo\r\n", "  password   7   <masked>\r\n"),
        ("ENABLE SECRET Mixed", "ENABLE SECRET <masked>"),
    ],
)
def test_mask_line_masks_known_secret_forms(line: str, expected: str) -> None:
    masked, count = ev.mask_line(line)
    assert masked == expected
    assert count == 1


@pytest.mark.parametrize(
    "line",
    [
        "service password-encryption",
        "ip access-list extended GUEST_IN",
        " 10 permit tcp 10.1.10.0 0.0.0.255 host 10.1.200.10 eq 443 log GUESTTAG",
        "router ospf 1",
        "key chain OSPF-KEYS",
        " key 1",
        " neighbor 192.0.2.1 send-community",
        "password",
        "snmp-server host 192.0.2.9",
        "snmp-server host 192.0.2.9 version 2c",
        "",
        "!\n",
    ],
)
def test_mask_line_leaves_other_lines_unchanged(line: str) -> None:
    assert ev.mask_line(line) == (line, 0)


def test_mask_line_masks_a_keyword_used_as_a_value() -> None:
    assert ev.mask_line("password secret foo") == ("password <masked> <masked>", 2)


def test_mask_text_keeps_line_endings_and_counts_every_line() -> None:
    text = "hostname edge\r\nenable secret 5 abc\nsnmp-server community public RO\n!"
    masked, count = ev.mask_text(text)
    assert masked == (
        "hostname edge\r\nenable secret 5 <masked>\nsnmp-server community <masked> RO\n!"
    )
    assert count == 2  # noqa: PLR2004


# ------------------------------------------------------------------ masking: properties

KEYWORDS = (
    "password",
    "secret",
    "authentication-key",
    "key-string",
    "md5",
    "community",
    "key",
    "snmp-server",
    "host",
    "tacacs-server",
    "radius-server",
    "traps",
    "informs",
    "version",
)
"""Every word the masking rules react to, so that Hypothesis mixes them into random text."""

WORD = st.one_of(
    st.sampled_from(KEYWORDS),
    st.sampled_from(("7", "0", "5", "3", "2c", "RO", "enable", "username", "ip", "ospf")),
    st.text(
        alphabet=st.characters(blacklist_categories=("Cs", "Zs", "Zl", "Zp", "Cc")),
        min_size=1,
        max_size=12,
    ),
)
SPACE = st.sampled_from((" ", "  ", "\t", " \t "))
LINE_END = st.sampled_from(("\n", "\r\n", ""))


@st.composite
def config_line(draw: st.DrawFn) -> str:
    """A random config-like line: optional indent, words from :data:`WORD`, any line ending."""
    words = draw(st.lists(WORD, max_size=8))
    indent = draw(st.sampled_from(("", " ", "  ")))
    spaces = [draw(SPACE) for _ in words]
    body = "".join(space + word for space, word in zip(spaces, words, strict=True)).lstrip()
    return indent + body + draw(LINE_END)


CONFIG_TEXT = st.lists(config_line(), max_size=12).map("".join)
WHITESPACE = re.compile(r"\s+")


@given(CONFIG_TEXT)
def test_masking_is_idempotent(text: str) -> None:
    once, _ = ev.mask_text(text)
    twice, count = ev.mask_text(once)
    assert twice == once
    assert count == 0


@given(CONFIG_TEXT)
def test_masking_only_replaces_whole_words_with_the_mask(text: str) -> None:
    masked, count = ev.mask_text(text)
    assert WHITESPACE.findall(masked) == WHITESPACE.findall(text)
    assert masked.splitlines(keepends=True) == [
        ev.mask_line(line)[0] for line in text.splitlines(keepends=True)
    ]
    before, after = text.split(), masked.split()
    assert len(before) == len(after)
    changed = [(old, new) for old, new in zip(before, after, strict=True) if old != new]
    assert all(new == ev.MASK for _, new in changed)
    assert count == len(changed)


@given(
    st.lists(
        st.text(
            alphabet="abcdefghijklmnopqrstuvwxyz0123456789.-_/", min_size=1, max_size=10
        ).filter(lambda word: word not in KEYWORDS),
        max_size=10,
    )
)
def test_text_without_keywords_is_unchanged(words: list[str]) -> None:
    text = " ".join(words) + "\n"
    assert ev.mask_text(text) == (text, 0)


@given(
    st.sampled_from(
        (
            "enable secret {}",
            "enable secret 5 {}",
            "username u password 0 {}",
            " password 7 {}",
            "snmp-server community {} RO",
            "snmp-server host 192.0.2.1 version 2c {}",
            " ip ospf authentication-key {}",
            " ip ospf message-digest-key 1 md5 {}",
            "tacacs-server key 7 {}",
        )
    ),
    st.text(alphabet="ABCDEFabcdef0123456789$!@#%^&*", min_size=2, max_size=24),
)
def test_injected_secret_never_survives(template: str, secret: str) -> None:
    masked, count = ev.mask_line(template.format(secret))
    assert secret not in masked.split()
    assert count >= 1


JSON_VALUES = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | CONFIG_TEXT,
    lambda children: (
        st.lists(children, max_size=4) | st.dictionaries(st.text(max_size=8), children, max_size=4)
    ),
    max_leaves=20,
)


def _shape(value: Any) -> Any:
    """Replace every string by ``str`` so two values can be compared by shape only."""
    if isinstance(value, str):
        return str
    if isinstance(value, list):
        return [_shape(item) for item in value]
    if isinstance(value, dict):
        return {key: _shape(item) for key, item in value.items()}
    return value


@given(JSON_VALUES)
def test_mask_value_keeps_shape_keys_and_non_strings(value: Any) -> None:
    masked, count = ev.mask_value(value)
    assert _shape(masked) == _shape(value)
    assert count == ev.mask_value(json.loads(json.dumps(value)))[1]
    assert ev.mask_value(masked) == (masked, 0)


def test_mask_answer_masks_rows_only_and_copies() -> None:
    answer = {
        "answerElements": [
            {
                "metadata": {"columnMetadata": [{"description": "the password 7 column"}]},
                "rows": [{"Text": "enable secret 5 abc", "Line": 3}],
            },
            {"class": "no rows here"},
            "not a dict",
        ],
        "question": {"instance": {"description": "snmp community strings"}},
        "status": "SUCCESS",
    }
    original = json.loads(json.dumps(answer))
    masked, count = ev.mask_answer(answer)
    assert count == 1
    assert masked["answerElements"][0]["rows"] == [{"Text": "enable secret 5 <masked>", "Line": 3}]
    assert masked["answerElements"][0]["metadata"] == original["answerElements"][0]["metadata"]
    assert masked["question"] == original["question"]
    assert answer == original


def test_mask_answer_without_elements_is_unchanged() -> None:
    assert ev.mask_answer({"status": "FAILURE"}) == ({"status": "FAILURE"}, 0)


# ------------------------------------------------------------------ hash manifest


def test_sha256_bytes_known_vector() -> None:
    assert ev.sha256_bytes(b"abc") == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )


def test_file_manifest_is_sorted_relative_and_exact(tmp_path: Path) -> None:
    (tmp_path / "b").mkdir()
    files = {"b/z.cfg": b"hostname z\n", "a.yaml": b"x: 1\n", "b/a.cfg": b""}
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
    entries = ev.file_manifest([tmp_path / name for name in files], tmp_path)
    assert [entry.path for entry in entries] == ["a.yaml", "b/a.cfg", "b/z.cfg"]
    for entry in entries:
        data = files[entry.path]
        assert entry.sha256 == hashlib.sha256(data).hexdigest()
        assert entry.bytes == len(data)
        assert entry.as_json() == {"path": entry.path, "sha256": entry.sha256, "bytes": len(data)}


@given(st.binary(max_size=256))
def test_file_manifest_hash_changes_with_any_byte(data: bytes) -> None:
    assert ev.sha256_bytes(data) == hashlib.sha256(data).hexdigest()
    assert ev.sha256_bytes(data + b"\n") != ev.sha256_bytes(data)


def test_file_manifest_rejects_outside_duplicate_missing_and_folders(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    inside = root / "a.cfg"
    inside.write_text("x\n", encoding="utf-8")
    outside = tmp_path / "b.cfg"
    outside.write_text("y\n", encoding="utf-8")
    with pytest.raises(ev.EvidenceInputError, match="outside"):
        ev.file_manifest([outside], root)
    with pytest.raises(ev.EvidenceInputError, match="listed twice"):
        ev.file_manifest([inside, root / "." / "a.cfg"], root)
    with pytest.raises(ev.EvidenceInputError, match="not a regular file"):
        ev.file_manifest([root / "missing.cfg"], root)
    with pytest.raises(ev.EvidenceInputError, match="not a regular file"):
        ev.file_manifest([root], tmp_path)


def _make_link(link: Path, target: Path) -> None:
    """Create a directory link (a symlink, or a junction on Windows without the privilege)."""
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        import _winapi  # noqa: PLC0415

        _winapi.CreateJunction(str(target), str(link))


def test_file_manifest_rejects_a_linked_entry(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "root" / "link"
    link.parent.mkdir()
    _make_link(link, target)
    with pytest.raises(ev.EvidenceInputError, match="not a regular file"):
        ev.file_manifest([link], tmp_path / "root")


@pytest.mark.parametrize("name", DEMO_CASES)
def test_saved_demo_manifest_matches_the_committed_inputs(name: str) -> None:
    """The input hashes in every saved manifest are those of the case files in the repository."""
    manifest = json.loads((EVIDENCE / "demo" / name / "manifest.json").read_text(encoding="utf-8"))
    inputs = ev.load_case_inputs(CASES, "demo", name)
    expected = [
        entry.as_json() for entry in ev.file_manifest(ev.case_input_files(inputs), REPO_ROOT)
    ]
    assert manifest["inputs"] == expected
    assert manifest["format"] == ev.EVIDENCE_FORMAT
    assert manifest["masking"]["replacement"] == ev.MASK
    assert "@sha256:" in manifest["versions"]["image"]
    for key in ("batfish", "batfish_api", "pybatfish"):
        assert manifest["versions"][key]
    assert manifest["run"]["started_at"]
    assert manifest["run"]["duration_s"] > 0


@pytest.mark.parametrize("name", DEMO_CASES)
def test_saved_demo_outputs_match_their_manifest_hashes(name: str) -> None:
    """Every saved evidence file is listed in the manifest with its SHA-256, and nothing else is.

    Files under ``chain/`` are earlier manifests, not outputs; each is checked apart: its name is
    the chain hash of its content, and the head's ``prev_manifest_sha256`` names one of them.
    """
    folder = EVIDENCE / "demo" / name
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    listed = {entry["path"]: entry["sha256"] for entry in manifest["outputs"]}
    files = [path for path in folder.rglob("*") if path.is_file() and path.name != "manifest.json"]
    chain = folder / ev.CHAIN_DIR
    on_disk = {
        path.relative_to(folder).as_posix(): ev.sha256_bytes(path.read_bytes())
        for path in files
        if not path.is_relative_to(chain)
    }
    assert listed == on_disk
    assert len(listed) == NO_ANSWER_FILES + 3  # summary.json, summary.txt, change.diff

    links = {
        path.relative_to(chain).as_posix(): path for path in files if path.is_relative_to(chain)
    }
    for link_name, path in links.items():
        assert re.fullmatch(r"[0-9a-f]{64}\.json", link_name), link_name
        assert ev.manifest_sha256(json.loads(path.read_bytes())) == link_name.removesuffix(".json")
    previous = manifest.get("prev_manifest_sha256")
    if previous is None:
        assert not links, "chain links without a prev_manifest_sha256 in the head"
    else:
        assert f"{previous}.json" in links


# ------------------------------------------------------------------ inputs


def test_load_case_inputs_reads_a_demo_case() -> None:
    inputs = ev.load_case_inputs(CASES, "demo", "case1")
    assert inputs.case.id == "T1-INC-DEV-01"
    assert [path.name for path in inputs.configs["old"]] == [
        "acc.cfg",
        "core.cfg",
        "dc.cfg",
        "edge.cfg",
        "mgmt.cfg",
    ]
    assert "core.cfg" not in [path.name for path in inputs.configs["new"]]
    assert inputs.snapshot_dir("new") == (CASES / "demo" / "case1" / "new").resolve()
    files = ev.case_input_files(inputs)
    assert len(files) == len(ev.CASE_FILES) + 5 + 4


@pytest.mark.parametrize(
    ("group", "name"), [("demo", "../case1"), ("..", "case1"), ("demo", ""), ("de mo", "case1")]
)
def test_bad_names_are_rejected(group: str, name: str) -> None:
    with pytest.raises(ev.EvidenceInputError):
        ev.load_case_inputs(CASES, group, name)
    with pytest.raises(ev.EvidenceInputError):
        ev.resolve_output_dir(EVIDENCE, group, name)


def copy_case(tmp_path: Path, name: str = "case1") -> Path:
    """Copy one demo case into ``<tmp>/cases/demo/<name>``; return the cases folder."""
    cases = tmp_path / "cases"
    shutil.copytree(CASES / "demo" / name, cases / "demo" / name)
    return cases


def test_missing_case_and_case_file_are_rejected(tmp_path: Path) -> None:
    cases = copy_case(tmp_path)
    with pytest.raises(ev.EvidenceInputError, match="does not exist"):
        ev.load_case_inputs(cases, "demo", "case9")
    (cases / "demo" / "case1" / "rules.yaml").unlink()
    with pytest.raises(ev.EvidenceInputError, match=r"rules\.yaml: missing"):
        ev.load_case_inputs(cases, "demo", "case1")


def test_invalid_case_file_is_an_input_error(tmp_path: Path) -> None:
    cases = copy_case(tmp_path)
    (cases / "demo" / "case1" / "rules.yaml").write_text("topology: T1\nrules: []\n", "utf-8")
    with pytest.raises(ev.EvidenceInputError, match="demo/case1: "):
        ev.load_case_inputs(cases, "demo", "case1")


def test_topologies_must_agree(tmp_path: Path) -> None:
    cases = copy_case(tmp_path)
    folder = cases / "demo" / "case1"
    for name in ("rules.yaml", "inventory_old.json", "inventory_new.json"):
        text = (folder / name).read_text("utf-8")
        (folder / name).write_text(
            text.replace("topology: T1", "topology: T2").replace(
                '"topology": "T1"', '"topology": "T2"'
            ),
            "utf-8",
        )
    with pytest.raises(ev.EvidenceInputError, match="different topologies"):
        ev.load_case_inputs(cases, "demo", "case1")


def test_config_folder_must_hold_only_cfg_files(tmp_path: Path) -> None:
    cases = copy_case(tmp_path)
    configs = cases / "demo" / "case1" / "new" / "configs"
    (configs / "notes.txt").write_text("x\n", "utf-8")
    with pytest.raises(ev.EvidenceInputError, match=r"only plain \*\.cfg"):
        ev.load_case_inputs(cases, "demo", "case1")
    shutil.rmtree(configs)
    configs.mkdir()
    with pytest.raises(ev.EvidenceInputError, match=r"has no \.cfg file"):
        ev.load_case_inputs(cases, "demo", "case1")
    shutil.rmtree(configs.parent)
    with pytest.raises(ev.EvidenceInputError):
        ev.load_case_inputs(cases, "demo", "case1")


def test_linked_case_folder_is_rejected(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    shutil.copytree(CASES / "demo" / "case1", outside)
    cases = tmp_path / "cases"
    (cases / "demo").mkdir(parents=True)
    _make_link(cases / "demo" / "case1", outside)
    with pytest.raises(ev.EvidenceInputError, match="outside"):
        ev.load_case_inputs(cases, "demo", "case1")


def test_image_from_compose_reads_the_pinned_digest(tmp_path: Path) -> None:
    image = ev.image_from_compose(REPO_ROOT / "docker-compose.yml")
    assert image.startswith("batfish/allinone@sha256:")
    unpinned = tmp_path / "compose.yml"
    unpinned.write_text("services:\n  batfish:\n    image: batfish/allinone:latest\n", "utf-8")
    with pytest.raises(ev.EvidenceInputError, match="pinned by digest"):
        ev.image_from_compose(unpinned)
    unpinned.write_text("- just a list\n", "utf-8")
    with pytest.raises(ev.EvidenceInputError, match="pinned by digest"):
        ev.image_from_compose(unpinned)
    with pytest.raises(ev.EvidenceInputError, match=r"missing\.yml"):
        ev.image_from_compose(tmp_path / "missing.yml")


# ------------------------------------------------------------------ canned Batfish answers


def canned(rows: list[dict[str, Any]], name: str = "q") -> dict[str, Any]:
    """A table answer shaped like a pybatfish answer, with a random-looking instance name."""
    return {
        "answerElements": [{"metadata": {"columnMetadata": []}, "rows": rows}],
        "question": {"instance": {"instanceName": f"__{name}_0001"}},
        "status": "SUCCESS",
    }


def trace_row(*dispositions: str) -> dict[str, Any]:
    """One reachability row with one trace per disposition."""
    flow = {"srcIp": "10.1.10.5", "dstIp": "10.1.200.10"}
    return {
        "Flow": flow,
        "Traces": [{"disposition": d} for d in dispositions],
        "TraceCount": len(dispositions),
    }


class FakeBackend:
    """Canned answers for every question; records what was loaded and asked."""

    def __init__(self, secret_warning: bool = False) -> None:
        self.loaded: list[tuple[Path, str]] = []
        self.asked: list[tuple[str, ...]] = []
        self.secret_warning = secret_warning

    def load(self, folder: Path, snapshot: str) -> None:
        self.loaded.append((folder, snapshot))

    def table(self, question: str, snapshot: str) -> dict[str, Any]:
        self.asked.append((question, snapshot))
        rows: dict[str, list[dict[str, Any]]] = {
            "fileParseStatus": [{"File_Name": "configs/edge.cfg", "Status": "PASSED"}],
            "parseWarning": [],
            "initIssues": [],
            "undefinedReferences": [],
            "layer3Edges": [{"Interface": "a"}, {"Interface": "b"}],
        }
        if snapshot == "new" and question == "parseWarning" and self.secret_warning:
            rows["parseWarning"] = [
                {"Filename": "configs/edge.cfg", "Line": 9, "Text": "snmp-server community xyz RO"}
            ]
        return canned(rows[question], question)

    def reachability(self, snapshot: str, flow: RuleFlow, action: str) -> dict[str, Any]:
        self.asked.append(("reachability", snapshot, flow.rule, action))
        if action == "FAILURE":
            return canned([trace_row("DENIED_IN")])
        return canned([])

    def differential(self, snapshot: str, reference: str, flow: RuleFlow) -> dict[str, Any]:
        self.asked.append(("differential", snapshot, reference, flow.rule))
        if flow.rule != "R4":
            return canned([])
        return canned(
            [
                {
                    "Flow": {"srcIp": "10.1.20.5", "dstIp": "10.1.200.10"},
                    "Snapshot_Traces": [{"disposition": "LOOP"}],
                    "Reference_Traces": [{"disposition": "DELIVERED_TO_SUBNET"}],
                }
            ]
        )

    def versions(self) -> dict[str, str]:
        return {"batfish": "1.0", "batfish_api": "0.0.0", "pybatfish": "1.0"}


def test_collect_answers_loads_the_unmasked_case_folders_and_asks_everything() -> None:
    inputs = ev.load_case_inputs(CASES, "demo", "case1")
    backend = FakeBackend()
    answers = ev.collect_answers(backend, inputs)
    assert backend.loaded == [(inputs.folder / "old", "old"), (inputs.folder / "new", "new")]
    assert len(answers) == NO_ANSWER_FILES
    assert "new/reachability/R6-FAILURE.json" in answers
    assert "differentialReachability/R1.json" in answers
    assert ("differential", "new", "old", "R1") in backend.asked


def test_flow_rejects_a_rule_whose_zone_is_missing(tmp_path: Path) -> None:
    cases = copy_case(tmp_path)
    inputs = ev.load_case_inputs(cases, "demo", "case1")
    inventory = inputs.inventories["new"]
    broken = inventory.model_copy(
        update={"zones": [zone for zone in inventory.zones if zone.name != "guest"]}
    )
    bad = ev.CaseInputs(
        inputs.group,
        inputs.name,
        inputs.folder,
        inputs.case,
        inputs.rules,
        {"old": inputs.inventories["old"], "new": broken},
        inputs.configs,
    )
    with pytest.raises(ev.EvidenceInputError, match="demo/case1 new"):
        ev.collect_answers(FakeBackend(), bad)


def test_answer_rows_rejects_bad_shapes() -> None:
    assert ev.answer_rows(canned([{"a": 1}])) == [{"a": 1}]
    with pytest.raises(ev.EvidenceInputError, match="answerElements"):
        ev.answer_rows({})
    with pytest.raises(ev.EvidenceInputError, match="answerElements"):
        ev.answer_rows({"answerElements": []})
    with pytest.raises(ev.EvidenceInputError, match="no rows"):
        ev.answer_rows({"answerElements": [{}]})


def test_zones_touched_uses_both_inventories() -> None:
    inputs = ev.load_case_inputs(CASES, "demo", "case1")
    rows = [
        {"Flow": {"srcIp": "10.1.20.5", "dstIp": "10.1.200.10"}},
        {"Flow": {"srcIp": "192.0.2.1", "dstIp": "10.1.201.53"}},
    ]
    assert ev.zones_touched(rows, inputs.inventories.values()) == ["dns", "payroll", "staff"]
    assert ev.zones_touched([], inputs.inventories.values()) == []


def test_summary_reads_counts_and_dispositions() -> None:
    inputs = ev.load_case_inputs(CASES, "demo", "case1")
    answers = ev.collect_answers(FakeBackend(secret_warning=True), inputs)
    summary = ev.build_summary(inputs, answers)
    new = summary["snapshots"]["new"]
    assert summary["case"] == "T1-INC-DEV-01"
    assert new["fileParseStatus"] == [["configs/edge.cfg", "PASSED"]]
    assert new["layer3Edges"] == 2  # noqa: PLR2004
    assert new["reachability"]["R1-FAILURE"] == {"rows": 1, "dispositions": ["DENIED_IN"]}
    assert new["reachability"]["R1-SUCCESS"] == {"rows": 0, "dispositions": []}
    assert summary["differentialReachability"]["R4"] == {
        "changed_flows": 1,
        "zones_touched": 2,
        "zones": ["payroll", "staff"],
        "new_dispositions": ["LOOP"],
        "old_dispositions": ["DELIVERED_TO_SUBNET"],
    }
    text = ev.format_summary(summary)
    assert "no verdict is computed here" in text
    assert "R4    1              2              payroll,staff  LOOP" in text
    assert "configs/edge.cfg  9     snmp-server community xyz RO" in text


# ------------------------------------------------------------------ writing and comparing

RUN = ev.RunRecord(
    {"batfish": "1.0", "image": "img@sha256:00"}, dt.datetime(2026, 12, 5, tzinfo=dt.UTC), 1.23456
)


def test_write_evidence_masks_copies_only_and_hashes_every_file(tmp_path: Path) -> None:
    """C35: the evidence copy is masked, the case file given to Batfish is not touched."""
    cases = copy_case(tmp_path)
    edge = cases / "demo" / "case1" / "new" / "configs" / "edge.cfg"
    edge.write_text(edge.read_text("utf-8") + "snmp-server community xyz RO\n", "utf-8")
    before = edge.read_bytes()
    inputs = ev.load_case_inputs(cases, "demo", "case1")
    backend = FakeBackend(secret_warning=True)
    answers = ev.collect_answers(backend, inputs)
    out = tmp_path / "evidence" / "demo" / "case1"
    manifest = ev.write_evidence(out, inputs, answers, RUN, repo_root=tmp_path)

    assert edge.read_bytes() == before  # the Batfish input is never masked
    assert backend.loaded[1] == (inputs.folder / "new", "new")
    warning = json.loads((out / "new" / "parseWarning.json").read_text("utf-8"))
    assert warning["answerElements"][0]["rows"][0]["Text"] == "snmp-server community <masked> RO"
    assert "xyz" not in (out / "change.diff").read_text("utf-8")
    assert "xyz" not in (out / "summary.txt").read_text("utf-8")
    assert manifest["masking"]["masked_values"] == 2  # noqa: PLR2004 (one answer row, one diff line)
    assert manifest["run"] == {
        "started_at": "2026-12-05T00:00:00+00:00",
        "duration_s": 1.235,
        "tool": "tools/evidence.py",
    }
    assert manifest["batfish_snapshots"] == {
        "old": "cases/demo/case1/old",
        "new": "cases/demo/case1/new",
    }
    edge_entry = next(e for e in manifest["inputs"] if e["path"].endswith("new/configs/edge.cfg"))
    assert edge_entry["sha256"] == hashlib.sha256(before).hexdigest()
    for entry in manifest["outputs"]:
        assert ev.sha256_bytes((out / entry["path"]).read_bytes()) == entry["sha256"]
    assert json.loads((out / "manifest.json").read_text("utf-8")) == manifest
    assert not list(out.parent.glob(".case1.tmp-*"))


def test_failed_write_keeps_the_previous_evidence(tmp_path: Path) -> None:
    inputs = ev.load_case_inputs(CASES, "demo", "case1")
    out = tmp_path / "evidence" / "demo" / "case1"
    out.mkdir(parents=True)
    (out / "old.txt").write_text("previous\n", "utf-8")
    answers: Mapping[str, Any] = {"new/fileParseStatus.json": canned([])}
    with pytest.raises(KeyError):
        ev.write_evidence(out, inputs, answers, RUN, repo_root=REPO_ROOT)
    assert (out / "old.txt").read_text("utf-8") == "previous\n"
    with pytest.raises(RuntimeError, match="boom"), ev._fresh_folder(out) as staging:
        (staging / "half.json").write_text("{}", "utf-8")
        raise RuntimeError("boom")
    assert sorted(p.name for p in out.parent.iterdir()) == ["case1"]
    assert (out / "old.txt").is_file()


def test_fresh_folder_refuses_to_replace_a_link(tmp_path: Path) -> None:
    target = tmp_path / "real"
    target.mkdir()
    link = tmp_path / "evidence" / "case1"
    link.parent.mkdir()
    _make_link(link, target)
    with pytest.raises(ev.EvidenceInputError, match="is a link"), ev._fresh_folder(link):
        pass
    assert target.is_dir()
    assert sorted(p.name for p in link.parent.iterdir()) == ["case1"]


def _write_case1(tmp_path: Path, folder: str, run: ev.RunRecord) -> Path:
    inputs = ev.load_case_inputs(CASES, "demo", "case1")
    out = tmp_path / folder
    ev.write_evidence(out, inputs, ev.collect_answers(FakeBackend(), inputs), run, REPO_ROOT)
    return out


def test_compare_evidence_ignores_only_volatile_fields(tmp_path: Path) -> None:
    saved = _write_case1(tmp_path, "saved", RUN)
    later = ev.RunRecord({"batfish": "2.0"}, dt.datetime(2027, 1, 1, tzinfo=dt.UTC), 9.0)
    fresh = _write_case1(tmp_path, "fresh", later)
    answer = fresh / "old" / "initIssues.json"
    data = json.loads(answer.read_text("utf-8"))
    data["question"]["instance"]["instanceName"] = "__initIssues_other"
    answer.write_text(json.dumps(data), "utf-8")
    assert ev.compare_evidence(saved, fresh) == []

    data["answerElements"][0]["rows"] = [{"Type": "Parse warning"}]
    answer.write_text(json.dumps(data), "utf-8")
    (fresh / "change.diff").write_text("other\n", "utf-8")
    (fresh / "extra.json").write_text("[]", "utf-8")
    (saved / "new" / "layer3Edges.json").unlink()
    manifest = json.loads((fresh / "manifest.json").read_text("utf-8"))
    manifest["inputs"][0]["sha256"] = "0" * 64
    (fresh / "manifest.json").write_text(json.dumps(manifest), "utf-8")
    assert ev.compare_evidence(saved, fresh) == [
        "extra.json: only in the fresh evidence",
        "new/layer3Edges.json: only in the fresh evidence",
        "change.diff: differs",
        "manifest.json: differs",
        "old/initIssues.json: differs",
    ]


def test_without_volatile_leaves_other_values() -> None:
    assert ev._without_volatile("a.json", [1]) == [1]
    assert ev._without_volatile("a.json", {"question": "text"}) == {"question": "text"}


# ------------------------------------------------------------------ collect_case, main


def test_collect_case_records_versions_image_and_time(tmp_path: Path) -> None:
    inputs = ev.load_case_inputs(CASES, "demo", "case5")
    out = tmp_path / "case5"
    manifest = ev.collect_case(FakeBackend(), inputs, out, "img@sha256:ab", REPO_ROOT)
    assert manifest["versions"] == {
        "batfish": "1.0",
        "batfish_api": "0.0.0",
        "pybatfish": "1.0",
        "image": "img@sha256:ab",
        "image_source": "docker-compose.yml (the pinned service image)",
    }
    assert manifest["case"]["id"] == "T1-SAFE-UW-01"
    started = dt.datetime.fromisoformat(manifest["run"]["started_at"])
    assert started.tzinfo is not None
    assert (out / "summary.txt").is_file()


def test_main_rejects_bad_input_before_contacting_batfish(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def never(*args: object, **kwargs: object) -> list[dict[str, Any]]:
        raise AssertionError("Batfish must not be contacted")

    monkeypatch.setattr(ev, "run_cases", never)
    out = ["--evidence-dir", str(tmp_path)]
    assert ev.main(["../case1", *out]) == ev.EXIT_BAD_INPUT
    assert ev.main(["case1", "--network-prefix", "bad prefix", *out]) == ev.EXIT_BAD_INPUT
    assert ev.main(["--group", "nope", *out]) == ev.EXIT_BAD_INPUT
    assert ev.main(["case9", *out]) == ev.EXIT_BAD_INPUT
    assert list(tmp_path.iterdir()) == []


def test_main_runs_every_case_and_reports_service_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    calls: list[tuple[list[str], str, ev.BatfishService]] = []

    def fake_run(
        jobs: list[tuple[ev.CaseInputs, Path]], image: str, service: ev.BatfishService
    ) -> list[dict[str, Any]]:
        calls.append(([inputs.name for inputs, _ in jobs], image, service))
        return [
            ev.collect_case(FakeBackend(), inputs, out_dir, image, REPO_ROOT)
            for inputs, out_dir in jobs
        ]

    monkeypatch.setattr(ev, "run_cases", fake_run)
    caplog.set_level("INFO", logger="changetwin.tools.evidence")
    assert ev.main(["--evidence-dir", str(tmp_path)]) == ev.EXIT_OK
    names, image, service = calls[-1]
    assert names == list(DEMO_CASES)
    assert image == ev.image_from_compose(REPO_ROOT / "docker-compose.yml")
    assert service == ev.BatfishService("127.0.0.1", 9996, "changetwin-evidence")
    assert sorted(p.name for p in (tmp_path / "demo").iterdir()) == list(DEMO_CASES)
    assert "demo/case1: wrote 44 files" in caplog.text
    assert "no verdict is computed here" in caplog.text

    def unreachable(*args: object) -> list[dict[str, Any]]:
        raise ev.BatfishServiceError("Batfish at 127.0.0.1:9996 failed: refused")

    monkeypatch.setattr(ev, "run_cases", unreachable)
    assert ev.main(["case1", "--evidence-dir", str(tmp_path)]) == ev.EXIT_SERVICE_ERROR
    assert "refused" in caplog.text


def test_list_cases_finds_only_case_folders(tmp_path: Path) -> None:
    cases = copy_case(tmp_path)
    (cases / "demo" / "notes").mkdir()
    (cases / "demo" / "README.md").write_text("x\n", "utf-8")
    assert ev._list_cases(cases, "demo") == ["case1"]
    assert ev._list_cases(CASES, "demo") == list(DEMO_CASES)


# ------------------------------------------------------------------ hash chain (ADR 0013 item 6)

RESULTS = {"changetwin": b'{"workflow": "changetwin"}\n', "batfish_only": b'{"x": 1}\n'}
SEALED = dt.datetime(2026, 12, 10, 9, 30, tzinfo=dt.UTC)


def test_masking_is_changetwin_masking() -> None:
    from changetwin import masking  # noqa: PLC0415

    assert (ev.mask_text, ev.mask_line, ev.mask_answer, ev.mask_value, ev.MASK) == (
        masking.mask_text,
        masking.mask_line,
        masking.mask_answer,
        masking.mask_value,
        masking.MASK,
    )


@given(JSON_VALUES)
def test_canonical_json_round_trips_with_one_lf(value: Any) -> None:
    data = ev.canonical_json(value)
    assert data.endswith(b"\n")
    assert data.count(b"\n") == 1  # newlines inside strings are escaped
    assert json.loads(data) == value
    assert ev.manifest_sha256(value) == hashlib.sha256(data).hexdigest()


@given(st.dictionaries(st.text(max_size=8), st.integers() | st.text(max_size=8), max_size=6))
def test_canonical_json_ignores_key_order_and_layout(value: dict[str, Any]) -> None:
    reordered = dict(reversed(list(value.items())))
    pretty = json.loads(json.dumps(value, indent=4))
    assert ev.canonical_json(reordered) == ev.canonical_json(value) == ev.canonical_json(pretty)


def test_canonical_json_is_utf8_sorted_and_compact() -> None:
    assert ev.canonical_json({"b": [1, 2], "a": "é"}) == '{"a":"é","b":[1,2]}\n'.encode()


def _chain_case(tmp_path: Path) -> tuple[Path, Path, ev.CaseInputs]:
    """A copied case and the folder of its evidence (nothing written yet)."""
    cases = copy_case(tmp_path)
    inputs = ev.load_case_inputs(cases, "demo", "case1")
    return cases, tmp_path / "evidence" / "demo" / "case1", inputs


def _collect(out: Path, inputs: ev.CaseInputs, root: Path) -> dict[str, Any]:
    return ev.write_evidence(out, inputs, ev.collect_answers(FakeBackend(), inputs), RUN, root)


def _head(out: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((out / "manifest.json").read_text("utf-8"))
    return data


def _chain_of_three(tmp_path: Path) -> tuple[Path, list[str]]:
    """Collect, collect again and seal: three links. Returns the folder and the heads' hashes."""
    _, out, inputs = _chain_case(tmp_path)
    heads = [ev.manifest_sha256(_collect(out, inputs, tmp_path))]
    heads.append(ev.manifest_sha256(_collect(out, inputs, tmp_path)))
    heads.append(ev.manifest_sha256(ev.seal_results(out, RESULTS, SEALED)))
    return out, heads


def test_a_chain_of_three_verifies(tmp_path: Path) -> None:
    out, heads = _chain_of_three(tmp_path)
    head = _head(out)
    assert ev.manifest_sha256(head) == heads[2]
    assert head["prev_manifest_sha256"] == heads[1]
    assert head["result_sha256"] == {
        "batfish_only": ev.sha256_bytes(RESULTS["batfish_only"]),
        "changetwin": ev.sha256_bytes(RESULTS["changetwin"]),
    }
    assert head["run"] == {
        "started_at": "2026-12-10T09:30:00+00:00",
        "tool": "tools/evidence.py seal (the pipeline run on this evidence)",
    }
    assert sorted(p.stem for p in (out / "chain").iterdir()) == sorted(heads[:2])
    middle = json.loads((out / "chain" / f"{heads[1]}.json").read_text("utf-8"))
    assert middle["prev_manifest_sha256"] == heads[0]
    assert middle["result_sha256"] is None
    first = json.loads((out / "chain" / f"{heads[0]}.json").read_text("utf-8"))
    assert first["prev_manifest_sha256"] is None
    assert ev.verify_evidence(out, tmp_path) == []
    assert not [p for p in out.iterdir() if p.name.startswith(".")]


def test_a_collection_after_a_seal_keeps_the_whole_chain(tmp_path: Path) -> None:
    out, heads = _chain_of_three(tmp_path)
    inputs = ev.load_case_inputs(tmp_path / "cases", "demo", "case1")
    fourth = _collect(out, inputs, tmp_path)
    assert fourth["prev_manifest_sha256"] == heads[2]
    assert not (out / "results").exists()  # results belong to the head they were sealed with
    assert len(list((out / "chain").iterdir())) == 3  # noqa: PLR2004
    assert ev.verify_evidence(out, tmp_path) == []


def test_one_changed_byte_in_an_input_is_reported(tmp_path: Path) -> None:
    out, _ = _chain_of_three(tmp_path)
    edge = tmp_path / "cases" / "demo" / "case1" / "new" / "configs" / "edge.cfg"
    expected = ev.sha256_bytes(edge.read_bytes())
    edge.write_bytes(edge.read_bytes().replace(b"!", b"#", 1))
    (problem,) = ev.verify_evidence(out, tmp_path)
    assert problem == (
        f"inputs: cases/demo/case1/new/configs/edge.cfg: sha256 expected {expected}, "
        f"found {ev.sha256_bytes(edge.read_bytes())}"
    )


def test_one_changed_byte_in_a_result_is_reported(tmp_path: Path) -> None:
    out, _ = _chain_of_three(tmp_path)
    result = out / "results" / "changetwin" / "result.json"
    result.write_bytes(result.read_bytes().replace(b"changetwin", b"changetwiN"))
    (problem,) = ev.verify_evidence(out, tmp_path)
    assert problem.startswith("results: results/changetwin/result.json: sha256 expected ")


def test_one_changed_byte_in_an_evidence_file_is_reported(tmp_path: Path) -> None:
    out, _ = _chain_of_three(tmp_path)
    (out / "summary.txt").write_bytes((out / "summary.txt").read_bytes() + b" ")
    (problem,) = ev.verify_evidence(out, tmp_path)
    assert problem.startswith("outputs: summary.txt: sha256 expected ")


def test_one_changed_byte_in_a_middle_manifest_is_reported(tmp_path: Path) -> None:
    out, heads = _chain_of_three(tmp_path)
    middle = out / "chain" / f"{heads[1]}.json"
    middle.write_bytes(middle.read_bytes().replace(b'"case1"', b'"case2"', 1))
    problems = ev.verify_evidence(out, tmp_path)
    assert problems[0].startswith(
        f"chain: link 1: chain/{heads[1]}.json: sha256 expected {heads[1]}, found "
    )
    assert problems[1:] == [f"chain: chain/{heads[0]}.json: not linked from the head"]


def test_a_layout_change_of_a_middle_manifest_is_not_an_edit(tmp_path: Path) -> None:
    out, heads = _chain_of_three(tmp_path)
    middle = out / "chain" / f"{heads[1]}.json"
    middle.write_text(json.dumps(json.loads(middle.read_text("utf-8"))), "utf-8")
    assert ev.verify_evidence(out, tmp_path) == []


def test_a_removed_manifest_breaks_the_chain(tmp_path: Path) -> None:
    out, heads = _chain_of_three(tmp_path)
    (out / "chain" / f"{heads[0]}.json").unlink()
    assert ev.verify_evidence(out, tmp_path) == [
        f"chain: link 2: manifest {heads[0]} is missing or unreadable "
        f"(chain/{heads[0]}.json); the chain is broken here"
    ]


def test_an_edited_head_shows_as_a_hash_mismatch(tmp_path: Path) -> None:
    out, _ = _chain_of_three(tmp_path)
    head = _head(out)
    head["result_sha256"]["changetwin"] = "0" * 64
    (out / "manifest.json").write_text(json.dumps(head), "utf-8")
    (problem,) = ev.verify_evidence(out, tmp_path)
    assert problem.startswith("results: results/changetwin/result.json: sha256 expected 000")


def test_added_files_are_reported(tmp_path: Path) -> None:
    out, heads = _chain_of_three(tmp_path)
    (out / "extra.json").write_text("{}", "utf-8")
    (out / "results" / "any_warning").mkdir()
    (out / "results" / "any_warning" / "result.json").write_text("{}", "utf-8")
    (out / "results" / "changetwin" / "notes.txt").write_text("x", "utf-8")
    (out / "chain" / "notes.txt").write_text("x", "utf-8")
    assert ev.verify_evidence(out, tmp_path) == [
        "outputs: extra.json: not listed in the manifest",
        "results: results/any_warning/result.json: not recorded in result_sha256",
        "results: results/changetwin/notes.txt: not recorded in result_sha256",
        "chain: chain/notes.txt: not linked from the head",
    ]
    del heads


def _rewrite(out: Path, change: Any) -> None:
    head = _head(out)
    change(head)
    (out / "manifest.json").write_text(json.dumps(head), "utf-8")


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (
            lambda m: m.update(format="other/1"),
            "manifest.json: format is not changetwin-evidence/1",
        ),
        (lambda m: m.pop("outputs"), "manifest.json: outputs is missing or not a list of objects"),
        (
            lambda m: m["outputs"].append(3),
            "manifest.json: outputs is missing or not a list of objects",
        ),
        (
            lambda m: m.update(inputs={}),
            "manifest.json: inputs is missing or not a list of objects",
        ),
        (
            lambda m: m.update(result_sha256=[1]),
            "manifest.json: result_sha256 is not an object or null",
        ),
        (lambda m: m["result_sha256"].update(magic="0" * 64), "results: 'magic' is not a workflow"),
        (
            lambda m: m.update(prev_manifest_sha256="HEAD"),
            "chain: link 1: prev_manifest_sha256 is not a SHA-256",
        ),
        (lambda m: m["inputs"].append({"path": 3}), "inputs: an entry has no path or sha256"),
        (
            lambda m: m["inputs"].append({"path": "../secret.cfg", "sha256": "0"}),
            "inputs: ../secret.cfg: path is absolute or uses '..'; not read",
        ),
        (
            lambda m: m["inputs"].append({"path": "/etc/passwd", "sha256": "0"}),
            "inputs: /etc/passwd: path is absolute or uses '..'; not read",
        ),
        (
            lambda m: m["inputs"].append({"path": "C:/x.cfg", "sha256": "0"}),
            "inputs: C:/x.cfg: path is absolute or uses '..'; not read",
        ),
        (
            lambda m: m["outputs"].append({"path": "gone.json", "sha256": "0"}),
            "outputs: gone.json: file is missing",
        ),
    ],
)
def test_broken_manifest_fields_are_reported(tmp_path: Path, change: Any, problem: str) -> None:
    out, _ = _chain_of_three(tmp_path)
    _rewrite(out, change)
    assert problem in ev.verify_evidence(out, tmp_path)


def test_unreadable_heads_are_reported(tmp_path: Path) -> None:
    out, _ = _chain_of_three(tmp_path)
    (out / "manifest.json").write_bytes(b"[1]")
    assert ev.verify_evidence(out, tmp_path) == ["manifest.json: not a JSON object"]
    (out / "manifest.json").write_bytes(b"{nope")
    assert ev.verify_evidence(out, tmp_path)[0].startswith(
        "manifest.json: manifest.json: not valid"
    )
    (out / "manifest.json").unlink()
    assert ev.verify_evidence(out, tmp_path) == [
        "manifest.json: manifest.json: missing, a link or not a regular file"
    ]


def test_a_loop_and_a_too_long_chain_are_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out, heads = _chain_of_three(tmp_path)
    monkeypatch.setattr(ev, "MAX_CHAIN_LINKS", 1)
    assert ev.verify_evidence(out, tmp_path) == [
        "chain: longer than 1 links; not followed further",
        f"chain: chain/{heads[0]}.json: not linked from the head",
    ]


def test_a_self_referencing_chain_is_reported_as_a_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "loop"
    (folder / "chain").mkdir(parents=True)
    sha = "a" * 64
    link = {"format": ev.EVIDENCE_FORMAT, "prev_manifest_sha256": sha}
    (folder / "chain" / f"{sha}.json").write_bytes(ev.canonical_json(link))
    head = {**link, "outputs": [], "inputs": []}
    (folder / "manifest.json").write_bytes(ev.canonical_json(head))
    # The stored link's real hash is not "a" * 64, so pretend it is, to reach the loop check.
    monkeypatch.setattr(ev, "manifest_sha256", lambda value: sha)
    assert ev.verify_evidence(folder, tmp_path) == [
        f"chain: link 1: manifest {sha} appears twice (a loop)"
    ]


def test_links_are_not_followed(tmp_path: Path) -> None:
    out, heads = _chain_of_three(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    shutil.move(out / "results", elsewhere)
    _make_link(out / "results", elsewhere)
    assert ev.verify_evidence(out, tmp_path)[-1] == "results: results/ is a link; not read"
    with pytest.raises(ev.EvidenceInputError, match="results/ is not a folder"):
        ev.seal_results(out, RESULTS, SEALED)
    chain_target = tmp_path / "chain-target"
    shutil.move(out / "chain", chain_target)
    _make_link(out / "chain", chain_target)
    problems = ev.verify_evidence(out, tmp_path)
    assert f"chain: link 1: manifest {heads[1]} is missing or unreadable" in problems[-1]
    with pytest.raises(ev.EvidenceInputError, match="chain/ is not a folder"):
        ev.seal_results(out, RESULTS, SEALED)


def test_a_path_through_a_link_is_not_read(tmp_path: Path) -> None:
    out, _ = _chain_of_three(tmp_path)
    real = tmp_path / "real"
    shutil.move(out / "old", real)
    _make_link(out / "old", real)
    problems = ev.verify_evidence(out, tmp_path)
    assert problems
    assert all("path goes through a link; not read" in p for p in problems)


def test_write_evidence_refuses_to_extend_a_broken_chain(tmp_path: Path) -> None:
    _, out, inputs = _chain_case(tmp_path)
    _collect(out, inputs, tmp_path)
    (out / "manifest.json").write_bytes(b"{broken")
    with pytest.raises(ev.EvidenceInputError, match="cannot extend the hash chain"):
        _collect(out, inputs, tmp_path)
    (out / "manifest.json").write_bytes(b"{}")
    (out / "chain").mkdir()
    (out / "chain" / "notes.txt").write_text("x", "utf-8")
    with pytest.raises(ev.EvidenceInputError, match=r"chain/notes.txt is not a chain link"):
        _collect(out, inputs, tmp_path)
    shutil.rmtree(out / "chain")
    (out / "chain").write_text("x", "utf-8")
    with pytest.raises(ev.EvidenceInputError, match="chain/ is not a folder"):
        _collect(out, inputs, tmp_path)


def test_seal_refuses_bad_requests(tmp_path: Path) -> None:
    _, out, inputs = _chain_case(tmp_path)
    with pytest.raises(ev.EvidenceInputError, match="must name workflows"):
        ev.seal_results(out, {}, SEALED)
    with pytest.raises(ev.EvidenceInputError, match=r"not \['magic'\]"):
        ev.seal_results(out, {"magic": b""}, SEALED)
    with pytest.raises(ev.EvidenceInputError, match=r"no manifest.json to seal"):
        ev.seal_results(out, RESULTS, SEALED)
    _collect(out, inputs, tmp_path)
    (out / "manifest.json").write_bytes(b"[]")
    with pytest.raises(ev.EvidenceInputError, match="is not a JSON object"):
        ev.seal_results(out, RESULTS, SEALED)


def test_seal_twice_replaces_the_results(tmp_path: Path) -> None:
    out, _ = _chain_of_three(tmp_path)
    ev.seal_results(out, {"any_warning": b"{}\n"}, SEALED)
    assert sorted(p.name for p in (out / "results").iterdir()) == ["any_warning"]
    assert ev.verify_evidence(out, tmp_path) == []


def test_write_atomic_refuses_a_link(tmp_path: Path) -> None:
    target = tmp_path / "real"
    target.mkdir()
    link = tmp_path / "manifest.json"
    _make_link(link, target)
    with pytest.raises(ev.EvidenceInputError, match="is a link"):
        ev._write_atomic(link, b"{}")
    big = tmp_path / "big.json"
    big.write_bytes(b"[" + b"0," * (ev.MAX_MANIFEST_BYTES // 2) + b"0]")
    with pytest.raises(ev.EvidenceInputError, match="larger than 1 MiB"):
        ev._read_json_file(big)


def test_a_failed_results_swap_leaves_no_staging_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out, _ = _chain_of_three(tmp_path)

    def refuse(self: Path, target: Path) -> Path:
        raise OSError("disk full")

    monkeypatch.setattr(Path, "rename", refuse)
    with pytest.raises(OSError, match="disk full"):
        ev.seal_results(out, RESULTS, SEALED)
    monkeypatch.undo()
    assert not [p for p in out.iterdir() if p.name.startswith(".")]
    assert ev.verify_evidence(out, tmp_path) == []  # the old results are still in place
    ev.seal_results(out, RESULTS, SEALED)  # the head's copy is already in chain/
    assert ev.verify_evidence(out, tmp_path) == []


def test_a_failed_first_seal_leaves_the_collection_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, out, inputs = _chain_case(tmp_path)
    _collect(out, inputs, tmp_path)

    def refuse(self: Path, target: Path) -> Path:
        raise OSError("disk full")

    monkeypatch.setattr(Path, "rename", refuse)
    with pytest.raises(OSError, match="disk full"):
        ev.seal_results(out, RESULTS, SEALED)
    monkeypatch.undo()
    assert not (out / "results").exists()
    assert ev.verify_evidence(out, tmp_path) == []


def test_a_failed_swap_puts_the_old_results_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out, _ = _chain_of_three(tmp_path)
    original = Path.rename
    calls: list[Path] = []

    def second_fails(self: Path, target: Path) -> Path:
        calls.append(self)
        if len(calls) == 2:  # noqa: PLR2004 - the staging folder's move into place
            raise OSError("disk full")
        return original(self, target)

    monkeypatch.setattr(Path, "rename", second_fails)
    with pytest.raises(OSError, match="disk full"):
        ev.seal_results(out, {"any_warning": b"{}\n"}, SEALED)
    monkeypatch.undo()
    assert not [p for p in out.iterdir() if p.name.startswith(".")]
    assert ev.verify_evidence(out, tmp_path) == []


def test_compare_evidence_ignores_the_chain_and_the_results(tmp_path: Path) -> None:
    out, _ = _chain_of_three(tmp_path)
    _, other, inputs = _chain_case(tmp_path / "second")
    _collect(other, inputs, tmp_path / "second")
    differences = ev.compare_evidence(out, other)
    assert not [d for d in differences if d.startswith(("chain/", "results/"))]
    assert "manifest.json: differs" not in differences


def test_the_committed_demo_evidence_verifies() -> None:
    for name in DEMO_CASES:
        assert ev.verify_evidence(EVIDENCE / "demo" / name) == []


# ------------------------------------------------------------------ verify and seal commands


def _demo_copy(tmp_path: Path) -> Path:
    evidence = tmp_path / "evidence"
    shutil.copytree(EVIDENCE / "demo", evidence / "demo")
    return evidence


def test_verify_command_on_the_demo_evidence(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    assert ev.main(["verify"]) == ev.EXIT_OK
    out = caplog.text
    assert out.count(": verified (head ") == len(DEMO_CASES)


def test_verify_command_names_the_edited_file(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    evidence = _demo_copy(tmp_path)
    answer = evidence / "demo" / "case3" / "new" / "parseWarning.json"
    answer.write_bytes(answer.read_bytes().replace(b"Text", b"Txet", 1))
    code = ev.main(["verify", "case3", "case5", "--evidence-dir", str(evidence)])
    assert code == ev.EXIT_MISMATCH
    out = caplog.text
    assert "demo/case3: outputs: new/parseWarning.json: sha256 expected " in out
    assert "demo/case5: verified" in out


def test_verify_command_refuses_bad_names(tmp_path: Path) -> None:
    assert ev.main(["verify", "../case1", "--evidence-dir", str(tmp_path)]) == ev.EXIT_BAD_INPUT


def test_seal_command_runs_the_pipeline_offline(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    evidence = _demo_copy(tmp_path)
    case_before = {
        p.relative_to(CASES).as_posix(): p.read_bytes()
        for p in (CASES / "demo").rglob("*")
        if p.is_file()
    }
    args = ["--evidence-dir", str(evidence), "--git-commit", "abcdef0"]
    assert ev.main(["seal", "case1", "case5", *args]) == ev.EXIT_OK
    assert "demo/case1: sealed any_warning, batfish_only, changetwin (head " in caplog.text
    assert ev.main(["verify", "--evidence-dir", str(evidence)]) == ev.EXIT_OK
    head = _head(evidence / "demo" / "case5")
    assert head["prev_manifest_sha256"] == ev.manifest_sha256(_head(EVIDENCE / "demo" / "case5"))
    result = json.loads(
        (evidence / "demo" / "case5" / "results" / "changetwin" / "result.json").read_text("utf-8")
    )
    assert result["git_commit"] == "abcdef0"
    assert [rule["verdict"] for rule in result["rules"]] == ["PASS"] * 4 + ["UNKNOWN", "PASS"]
    case_after = {
        p.relative_to(CASES).as_posix(): p.read_bytes()
        for p in (CASES / "demo").rglob("*")
        if p.is_file()
    }
    assert case_after == case_before


def test_seal_command_refuses_without_a_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    evidence = _demo_copy(tmp_path)
    args = ["seal", "case1", "--evidence-dir", str(evidence)]
    assert ev.main([*args, "--git-commit", "HEAD"]) == ev.EXIT_BAD_INPUT
    import changetwin.cli  # noqa: PLC0415

    monkeypatch.setattr(changetwin.cli, "read_git_commit", lambda start: None)
    assert ev.main(args) == ev.EXIT_BAD_INPUT
    monkeypatch.setattr(changetwin.cli, "read_git_commit", lambda start: "abcdef0")
    assert ev.main(args) == ev.EXIT_OK
    assert ev.main(
        ["seal", "case9", "--evidence-dir", str(evidence), "--git-commit", "abcdef0"]
    ) == (ev.EXIT_BAD_INPUT)


def test_seal_command_reports_a_file_error_in_one_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    evidence = _demo_copy(tmp_path)

    def refuse(*args: object, **kwargs: object) -> None:
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(ev, "seal_case", refuse)
    args = ["seal", "case1", "--evidence-dir", str(evidence), "--git-commit", "abcdef0"]
    assert ev.main(args) == ev.EXIT_BAD_INPUT
    assert "seal: could not read or write a file: Access is denied" in caplog.text
    assert "Traceback" not in caplog.text
