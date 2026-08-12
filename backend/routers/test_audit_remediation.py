"""
Merge gate for AUDIT_2026-08_HEX.md (S-1..S-4) and
docs/PDS_BREAK_INTEGRATION_SPEC.md §8 acceptance tests 1-7.

Design rule for this file: an assertion that can only pass is not a test.
Wherever the control is a refusal (a guard, a gate, a type-level impossibility)
there is a NEGATIVE CONTROL that removes the control and proves the failure
fires. Tests named `test_negative_control_*` are those.

Run:  cd backend && pytest routers/test_audit_remediation.py -q
"""

from __future__ import annotations

import csv
import ast
import copy
import hashlib
import importlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

_BACKEND = Path(__file__).resolve().parents[1]
_REPO = _BACKEND.parent
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

API_KEY_HEADER = {"X-Zeta-Api-Key": os.environ.get("ZETA_GRAPH_API_KEY", "test-key-abc123")}


# ===========================================================================
# S-1 — MSI matrix renamed, two-corpus null published
# ===========================================================================

ARTIFACT_STEM = "crc_tmb_matrix"
RETIRED_STEM = "crc_tmb_msi_matrix"
GENIE_DIR = _REPO / "datasets" / "genie_r20"
TOMBSTONE_TEXT = (
    "RENAMED__crc_tmb_msi_matrix_IS_NOW_crc_tmb_matrix"
    "__MSI_WAS_NEVER_POPULATED_IN_THIS_FILE__see_MSI_ABSENT.md"
)


@pytest.mark.parametrize("ext", ["csv", "parquet"])
def test_s1_renamed_artifact_exists(ext):
    assert (GENIE_DIR / f"{ARTIFACT_STEM}.{ext}").exists()


@pytest.mark.parametrize("ext", ["csv", "parquet"])
def test_s1_tombstone_at_retired_path(ext):
    """The retired path must exist and be inert.

    Deleting it would raise FileNotFoundError, which reads like a broken
    checkout and invites someone to regenerate the file. A tombstone says the
    name is retired and why.
    """
    p = GENIE_DIR / f"{RETIRED_STEM}.{ext}"
    assert p.exists(), "retired path must carry a tombstone, not be deleted"
    assert p.stat().st_size < 200, "tombstone must not be a data file"
    assert TOMBSTONE_TEXT in p.read_text(encoding="utf-8")


def test_s1_tombstone_cannot_be_read_as_the_old_matrix():
    """The whole point: MSI_STATUS must not be reachable from the old name."""
    pd = pytest.importorskip("pandas")
    d = pd.read_csv(GENIE_DIR / f"{RETIRED_STEM}.csv")
    assert d.shape[0] == 0
    assert "MSI_STATUS" not in d.columns
    with pytest.raises(KeyError):
        _ = d["MSI_STATUS"]


def test_s1_msi_null_is_structural_not_low_n():
    """MSI_ABSENT.md must state a denominator, not just 'unavailable'."""
    p = GENIE_DIR / "MSI_ABSENT.md"
    assert p.exists()
    body = p.read_text(encoding="utf-8")
    assert len(body) > 2000, "a two-corpus null needs its search documented"
    assert "24109" in body or "24,109" in body, "must state the denominator searched"


def test_s1_qc_receipt_records_the_rename():
    """Checked-in receipt must match what a rebuild would emit, so the rename
    is not something only the builder source remembers."""
    r = json.loads((GENIE_DIR / "crc_tmb_msi_qc_receipt.json").read_text())
    assert r.get("artifact") == ARTIFACT_STEM
    assert r.get("retired_artifact_name") == RETIRED_STEM
    assert "MSI_STATUS=pd.NA" in (r.get("retired_because") or "")
    assert r["msi"]["MSI_STATUS_non_null"] == 0
    assert r["msi"]["available"] is False


def test_s1_builder_has_inverse_fail_loud_gate():
    """If MSI ever DOES arrive, the builder must stop rather than silently
    start populating a column every downstream receipt says is empty."""
    src = (_REPO / "scripts" / "s14" / "build_genie_r20_crc_tmb_msi_matrix.py").read_text()
    assert f'ARTIFACT_STEM = "{ARTIFACT_STEM}"' in src
    assert f'RETIRED_ARTIFACT_STEM = "{RETIRED_STEM}"' in src
    tree = ast.parse(src)
    inverse_gates = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.If)
        and "msi_available" in ast.dump(n.test)
        and any(
            isinstance(s, ast.Raise) and "SystemExit" in ast.dump(s) for s in ast.walk(n)
        )
    ]
    assert inverse_gates, "no `if msi_available: raise SystemExit(...)` gate found"


#: A line may still contain the retired stem only if the same line marks it as
#: withdrawn. This is a STRUCTURAL rule, not a per-file exemption list: a new
#: file gets no free pass, and an existing file loses its pass the moment the
#: withdrawal language is edited out. Two of these are bare filenames
#: (the quarantined cBio bridge, the builder script) — naming a file is not
#: asserting that the file contains MSI.
WITHDRAWAL_MARKERS = (
    "retired_artifact_stem",
    "renamed__",
    "retired_artifact_name",
    "audit_2026_08_hex_s1_rename",
    "renamed",
    "was called",
    "used to be",
    "tombstone",
    "cbioportal_bridge",
    "crc_tmb_msi_qc_receipt",
    "build_genie_r20_crc_tmb_msi_matrix.py",
)


def _retired_stem_mentions():
    """(admissible, offending) mentions of the retired stem across the tree."""
    admissible, offenders = [], []
    for pat in ("*.py", "*.json", "*.md", "*.ts", "*.tsx"):
        for root in ("backend", "datasets", "scripts", "docs"):
            for f in (_REPO / root).rglob(pat):
                if "node_modules" in f.parts or f.name.startswith(RETIRED_STEM):
                    continue
                rel = str(f.relative_to(_REPO))
                if rel in GREP_EXEMPT:  # this file defines the rule
                    continue
                try:
                    txt = f.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                for i, line in enumerate(txt.splitlines(), 1):
                    if RETIRED_STEM not in line:
                        continue
                    where = f"{rel}:{i}: {line.strip()[:90]}"
                    low = line.lower()
                    if any(tok in low for tok in WITHDRAWAL_MARKERS):
                        admissible.append(where)
                    else:
                        offenders.append(where)
    return admissible, offenders


def test_s1_no_live_reference_to_the_retired_stem():
    """The old stem may survive only inside the record of its own withdrawal."""
    admissible, offenders = _retired_stem_mentions()
    assert not offenders, "live references to the retired stem:\n" + "\n".join(offenders)
    assert admissible, "no withdrawal record mentions the retired stem at all"


def test_negative_control_s1_grep_catches_an_unmarked_reintroduction(tmp_path):
    """Prove the marker rule is load-bearing: an unmarked mention is caught,
    and every marker in the list is actually doing work somewhere."""
    line = f"df = pd.read_parquet('datasets/genie_r20/{RETIRED_STEM}.parquet')"
    assert RETIRED_STEM in line
    assert not any(tok in line.lower() for tok in WITHDRAWAL_MARKERS), (
        "a plain re-read of the retired artifact must not look admissible"
    )
    admissible, _ = _retired_stem_mentions()
    unused = [
        tok
        for tok in WITHDRAWAL_MARKERS
        if not any(tok in a.lower() for a in admissible)
    ]
    assert not unused, f"dead marker(s) widening the rule for nothing: {unused}"


# ===========================================================================
# S-2 — the Immunoscore-from-TMB proxy is gone
# ===========================================================================

ENRICH_BUILDER = _REPO / "scripts" / "s14" / "build_enrichment_matrix.py"


PROXY_TOKENS = ("proxy_score", "IMMUNOSCORE_IC_PROXY", "IMMUNOSCORE_IS_PROXY")


def _docstring_node_ids(tree: ast.AST) -> set[int]:
    """id() of every node that is a module/class/function docstring.

    A docstring is a `Constant` in the AST but it is documentation, exactly like
    a comment. Counting it as executable would mean the only way to pass is to
    delete the record of what was removed — which is how a removal quietly
    becomes unverifiable.
    """
    out: set[int] = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(n, "body", None) or []
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                out.add(id(body[0].value))
    return out


def _executable_identifiers(src: str) -> set[str]:
    """Every name, attribute and string literal the parser actually sees.

    Comments are absent from the AST by construction and docstrings are excluded
    explicitly, which is the point: text saying *what was deleted* is
    documentation, and grepping the raw source cannot tell it apart from the
    thing itself.
    """
    tree = ast.parse(src)
    docs = _docstring_node_ids(tree)
    out: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and id(n) in docs:
            continue
        if isinstance(n, ast.Name):
            out.add(n.id)
        elif isinstance(n, ast.Attribute):
            out.add(n.attr)
        elif isinstance(n, ast.arg):
            out.add(n.arg)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str):
            out.add(n.value)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(n.name)
    return out


def test_s2_no_tmb_derived_immunoscore_proxy():
    src = ENRICH_BUILDER.read_text()
    live = _executable_identifiers(src)
    back = [t for t in PROXY_TOKENS if any(t in ident for ident in live)]
    assert not back, f"TMB>=20 -> Immunoscore 'high' proxy is back in executable code: {back}"
    assert 'IMMUNOSCORE_REASON_CODE = "no_validated_assay_in_corpus"' in src


def test_negative_control_s2_proxy_detector_sees_code_but_not_comments():
    """The detector must fire on a reintroduction and stay silent on the
    comment that documents the removal. Otherwise it is a grep with extra steps."""
    def fires(s: str) -> bool:
        return any(t in i for t in PROXY_TOKENS for i in _executable_identifiers(s))

    assert fires("IMMUNOSCORE_IC_PROXY = df.TMB_NONSYNONYMOUS >= 20\n"), "code"
    assert fires('row["IMMUNOSCORE_IS_PROXY"] = tmb >= 20\n'), "string key"
    assert not fires("# removed under S-2: IMMUNOSCORE_IC_PROXY = TMB >= 20\nx = 1\n"), "comment"
    assert not fires('"""Removed: IMMUNOSCORE_IS_PROXY was TMB>=20."""\nx = 1\n'), "docstring"


def test_s2_the_remediation_receipt_is_measured_not_asserted():
    """A receipt that hardcodes `0` reports zero whether or not the proxy came
    back. The count must be derived from the rows the builder actually wrote."""
    src = ENRICH_BUILDER.read_text()
    tree = ast.parse(src)
    literal_zeros = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "proxy_true" for t in n.targets)
        and isinstance(n.value, ast.Constant)
    ]
    assert not literal_zeros, "proxy_true is asserted as a literal, not measured"
    measured = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "proxy_true" for t in n.targets)
        and isinstance(n.value, ast.Call)
        and isinstance(n.value.func, ast.Name)
        and n.value.func.id == "sum"
    ]
    assert measured, "proxy_true must be a sum over the written records"


def test_s2_emits_a_reason_code_not_a_boolean_flag():
    """A boolean `has_proxy=False` is an invitation to flip it. The column
    carries None plus a reason code, so there is nothing to flip."""
    src = ENRICH_BUILDER.read_text()
    assert '"IMMUNOSCORE_IC": None' in src or "'IMMUNOSCORE_IC': None" in src
    assert "IMMUNOSCORE_IC_REASON_CODE" in src


def test_s2_null_contract_is_enforced_at_build_time():
    src = ENRICH_BUILDER.read_text()
    tree = ast.parse(src)
    names = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    assert "NullContractViolation" in names
    assert "_enforce_null_contract" in names
    called = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Name)
        and n.func.id == "_enforce_null_contract"
    ]
    assert called, "_enforce_null_contract is defined but never called"


def test_negative_control_s2_null_contract_raises_when_prose_softens():
    """Prove the contract check is load-bearing: strip 'do not invent' from a
    feed and the builder must refuse."""
    spec = importlib.util.spec_from_file_location("_s2_builder", ENRICH_BUILDER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # module-level code must be import-safe

    field = "immunoscore_ic"  # the field name the builder actually enforces
    good = {"null_contract": {field: "do not invent an Immunoscore; leave it null"}}
    mod._enforce_null_contract(good, field)  # no raise

    softened = {"null_contract": {field: "estimate the Immunoscore where possible"}}
    with pytest.raises(mod.NullContractViolation):
        mod._enforce_null_contract(softened, field)
    # A feed that simply drops the clause must fail too — silence is not consent.
    with pytest.raises(mod.NullContractViolation):
        mod._enforce_null_contract({}, field)
    with pytest.raises(mod.NullContractViolation):
        mod._enforce_null_contract({"null_contract": {}}, field)


def test_s2_shipped_feeds_satisfy_the_contract_they_declare():
    """The guard is only worth having if the checked-in feeds pass it. Run the
    real enforcement against the real feeds rather than a fixture."""
    spec = importlib.util.spec_from_file_location("_s2_builder2", ENRICH_BUILDER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    feeds = [
        _REPO / "datasets" / "genie_r20" / "enrichment_model_v1_feed.json",
        _REPO / "datasets" / "genie_r20" / "enrichment_model_v2_feed.json",
    ]
    checked = 0
    for f in feeds:
        if not f.exists():
            continue
        mod._enforce_null_contract(json.loads(f.read_text()), "immunoscore_ic")
        checked += 1
    assert checked == 2, "both enrichment feeds must be present and contract-clean"


# ===========================================================================
# S-3 — GENIE builders carry no developer-machine paths
# ===========================================================================

S14_BUILDERS = (
    _REPO / "scripts" / "s14" / "build_enrichment_matrix.py",
    _REPO / "scripts" / "s14" / "build_genie_r20_crc_tmb_msi_matrix.py",
)


@pytest.mark.parametrize("builder", S14_BUILDERS, ids=lambda p: p.name)
def test_s3_no_absolute_developer_paths(builder):
    src = builder.read_text()
    bad = re.findall(r"/(?:Users|home)/[A-Za-z0-9._-]+", src)
    assert not bad, f"hardcoded developer path(s) in {builder.name}: {sorted(set(bad))}"


@pytest.mark.parametrize("builder", S14_BUILDERS, ids=lambda p: p.name)
def test_s3_root_is_derived_from_file_and_overridable(builder):
    """Whitespace-insensitive: black wraps the `os.environ.get(...)` call across
    four lines in one builder and one line in the other. Compare the parsed
    source, not the formatter's line breaks."""
    src = builder.read_text()
    flat = " ".join(src.split())
    assert "Path(__file__).resolve().parents[2]" in flat
    assert 'os.environ.get( "GENIE_DATA_DIR"' in flat or 'os.environ.get("GENIE_DATA_DIR"' in flat

    tree = ast.parse(src)
    env_reads = {
        n.args[0].value
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr == "get"
        and isinstance(n.func.value, ast.Attribute)
        and n.func.value.attr == "environ"
        and n.args
        and isinstance(n.args[0], ast.Constant)
    }
    assert "GENIE_DATA_DIR" in env_reads, f"env override not wired: {sorted(env_reads)}"


# ===========================================================================
# S-4 — synthetic seeds cannot run, or ship unguarded, in production
# ===========================================================================


def _guard():
    return importlib.import_module("services.synthetic_seed_guard")


def test_s4_config_exposes_env():
    from config import cfg

    assert hasattr(cfg, "ENV") and hasattr(cfg, "IS_PRODUCTION")
    assert cfg.IS_PRODUCTION == (cfg.ENV in ("production", "prod"))


def test_s4_every_registered_seeder_is_neutralised():
    g = _guard()
    report = g.audit_synthetic_seeds()
    assert report["registered"] >= 3
    assert report["unguarded"] == [], report
    assert g.enforce_no_synthetic_seeds_in_production("production")["status"] == "ok"


def test_s4_registry_covers_both_seeders_named_in_the_audit():
    g = _guard()
    named = {s.seed_id for s in g.SYNTHETIC_SEEDS if "named" in s.provenance}
    assert {"biotech_tcga_demo", "legacy_reporting_duckdb"} <= named


def test_s4_calling_a_seeder_in_production_raises(monkeypatch):
    g = _guard()

    @g.refuse_in_production("biotech_tcga_demo")
    def _fake_seeder():
        return "wrote synthetic rows"

    monkeypatch.setenv("ENV", "development")
    assert _fake_seeder() == "wrote synthetic rows"
    monkeypatch.setenv("ENV", "production")
    with pytest.raises(g.SyntheticSeedInProduction):
        _fake_seeder()
    monkeypatch.setenv("ENV", "prod")
    with pytest.raises(g.SyntheticSeedInProduction):
        _fake_seeder()


def test_s4_there_is_no_bypass_variable(monkeypatch):
    """A flag that turns the guard off while ENV=production would reinstate the
    defect. Assert none of the obvious spellings work."""
    g = _guard()

    @g.refuse_in_production("legacy_reporting_duckdb")
    def _fake_seeder():
        return "wrote synthetic rows"

    monkeypatch.setenv("ENV", "production")
    for var in (
        "ALLOW_SYNTHETIC_SEEDS",
        "SYNTHETIC_SEEDS_OK",
        "SKIP_SYNTHETIC_SEED_GUARD",
        "ZETA_ALLOW_SYNTHETIC",
        "DISABLE_SYNTHETIC_SEED_GUARD",
    ):
        monkeypatch.setenv(var, "1")
        with pytest.raises(g.SyntheticSeedInProduction):
            _fake_seeder()
        monkeypatch.delenv(var)


def test_negative_control_s4_boot_guard_fires_on_an_undecorated_seeder(tmp_path):
    """Synthesise a seeder with no decorator and prove boot refuses in prod."""
    g = _guard()
    art = tmp_path / "rogue_seeder.py"
    art.write_text("import random\n\ndef seed_rogue():\n    return random.random()\n")
    entry = g.SyntheticSeed(
        seed_id="rogue",
        artifact=str(art.relative_to(art.anchor)),
        qualname="seed_rogue",
        writes_to="nowhere",
        generators=("random.random",),
        provenance="test",
        fix="decorate it",
    )
    object.__setattr__(entry, "artifact", str(art))  # absolute for the test

    class _Abs(type(entry)):
        pass

    status = g.inspect_seed(entry) if art.exists() else None
    # `entry.path` joins on _REPO_ROOT; feed the guard an absolute path instead.
    import types

    monkey = types.SimpleNamespace(path=art)
    for attr in ("seed_id", "artifact", "qualname", "writes_to", "generators", "provenance", "fix"):
        setattr(monkey, attr, getattr(entry, attr))
    status = g.inspect_seed(monkey)
    assert status["artifact_present"] is True
    assert status["definition_present"] is True
    assert status["neutralized_static"] is False
    assert "carries no @refuse_in_production" in status["reason"]

    art.write_text(
        "import random\nfrom services.synthetic_seed_guard import refuse_in_production\n\n"
        '@refuse_in_production("rogue")\n'
        "def seed_rogue():\n    return random.random()\n"
    )
    assert g.inspect_seed(monkey)["neutralized_static"] is True


def test_s4_zeta_store_invariant_is_executable():
    g = _guard()
    assert g.assert_live_store_not_conflated()["status"] == "enforced"


def test_negative_control_s4_conflation_check_catches_a_real_violation(tmp_path, monkeypatch):
    """Prove the invariant check inspects CODE, not just the docstring."""
    g = _guard()
    src = (_REPO / g.ZETA_STORE_ARTIFACT).read_text()
    assert " ".join(g.ZETA_STORE_INVARIANT_SENTENCE.split()) in " ".join(src.split())

    violating = src + '\n\n_LEAK = "backend/data/biotech/biotech.duckdb"\n'
    fake_repo = tmp_path
    (fake_repo / "backend" / "federation").mkdir(parents=True)
    (fake_repo / g.ZETA_STORE_ARTIFACT).write_text(violating)
    monkeypatch.setattr(g, "_REPO_ROOT", fake_repo)
    with pytest.raises(g.LiveStoreConflationError) as exc:
        g.assert_live_store_not_conflated()
    assert "executable code references it" in str(exc.value)

    # ...and that a docstring mention alone is still fine.
    (fake_repo / g.ZETA_STORE_ARTIFACT).write_text(src)
    assert g.assert_live_store_not_conflated()["status"] == "enforced"


def test_s4_deploy_config_activates_the_guard():
    yaml = pytest.importorskip("yaml")
    d = yaml.safe_load((_REPO / "render.yaml").read_text())
    api = next(s for s in d["services"] if s.get("name") == "zetabridge-api")
    env = {e["key"]: e.get("value") for e in api["envVars"]}
    assert env.get("ENV") == "production"


# ===========================================================================
# Acceptance test 7 — retired v3 backbone must not be seeded
# ===========================================================================


def test_acceptance_7_seeder_refuses_the_retired_backbone(monkeypatch):
    from services import crc_ipd_seed as seeder

    csv = seeder._DEFAULT_CSV
    assert csv.exists(), "v3 is still in the tree; the refusal must be live"
    assert seeder._file_sha256(csv) == seeder.RETIRED_V3_SHA256, (
        "v3 hash drifted; either it was re-derived (then update RETIRED_V3_SHA256 "
        "deliberately) or the artifact is corrupt"
    )

    monkeypatch.setenv("CRC_IPD_SEED_ON_BOOT", "1")
    monkeypatch.delenv("CRC_IPD_DSN", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("CRC_IPD_CSV_PATH", raising=False)
    with pytest.raises(seeder.RetiredArtifactSeedRefusal):
        seeder.seed_crc_ipd_if_configured()


def test_acceptance_7_fires_without_a_database_configured(monkeypatch):
    """Gate ordering: the refusal must precede the DSN check, otherwise it only
    ever fires in the one environment where it is most expensive to learn."""
    from services import crc_ipd_seed as seeder

    src = Path(seeder.__file__).read_text()
    body = src.split("def seed_crc_ipd_if_configured")[1]
    assert body.index("refuse_retired_artifact") < body.index("CRC_IPD_DSN")


def test_acceptance_7_admits_a_rederived_artifact(tmp_path, monkeypatch):
    """Content-hash, not filename: a genuinely re-derived v3 passes."""
    from services import crc_ipd_seed as seeder

    p = tmp_path / "crc_ipd_harmonized_v3.csv"
    p.write_bytes(seeder._DEFAULT_CSV.read_bytes() + b"\n")
    assert seeder.refuse_retired_artifact(p)["status"] == "admissible"


def test_acceptance_7_refusal_escapes_the_lifespan_handler():
    """main.py downgrades generic seed failures to a WARNING. This one must not
    be downgraded."""
    src = (_BACKEND / "main.py").read_text()
    tree = ast.parse(src)
    handlers = [h for h in ast.walk(tree) if isinstance(h, ast.ExceptHandler)]
    retired = [
        h
        for h in handlers
        if h.type is not None and "RetiredArtifactSeedRefusal" in ast.dump(h.type)
    ]
    assert retired, "main.py has no RetiredArtifactSeedRefusal handler"
    assert any(isinstance(s, ast.Raise) for h in retired for s in ast.walk(h)), (
        "the handler must re-raise"
    )
    # ...and it must be ordered BEFORE the bare `except Exception`.
    for t in ast.walk(tree):
        if isinstance(t, ast.Try):
            names = [
                "RetiredArtifactSeedRefusal"
                if h.type is not None and "RetiredArtifactSeedRefusal" in ast.dump(h.type)
                else "Exception"
                for h in t.handlers
            ]
            if "RetiredArtifactSeedRefusal" in names and "Exception" in names:
                assert names.index("RetiredArtifactSeedRefusal") < names.index("Exception")


def test_acceptance_7_deploy_no_longer_seeds_the_retired_backbone():
    yaml = pytest.importorskip("yaml")
    d = yaml.safe_load((_REPO / "render.yaml").read_text())
    api = next(s for s in d["services"] if s.get("name") == "zetabridge-api")
    env = {e["key"]: e.get("value") for e in api["envVars"]}
    assert env.get("CRC_IPD_SEED_ON_BOOT") == "0", (
        "render.yaml would boot-refuse: v3 is present and unmodified"
    )


# ===========================================================================
# PDS band arithmetic — spec §3.3 / §3.4, acceptance test 5
# ===========================================================================


def test_band_reproduces_the_published_wilson_interval():
    from pds_break import bands

    lo, centre, hi = bands.wilson_interval(153, 3063)
    assert round(hi, 4) == 0.0582, "published bound_upper"
    assert round(lo, 4) == 0.0428, "published bound_lower"


def test_the_published_point_estimate_is_the_raw_proportion_not_the_wilson_centre():
    """A real 0.05 pp discrepancy, interrogated rather than rounded away.

    Wilson's interval is not symmetric about p̂; its centre is the shrunk value
    (x + z²/2)/(n + z²) = 0.05051, while the spec publishes point_estimate
    0.0500, which is exactly 153/3063 = 0.049951. These are different
    estimators and the 0.05 pp gap between them is deterministic, not a
    rounding artefact. Pinning both stops a future reader from "fixing" the
    published figure to the interval's centre and silently changing the
    quantity being reported.
    """
    from pds_break import bands

    lo, centre, hi = bands.wilson_interval(153, 3063)
    raw = 153 / 3063
    assert round(raw, 4) == 0.0500
    assert bands.CONTAMINATION_BAND.point_estimate == 0.0500
    assert round(centre, 4) == 0.0505, "Wilson centre, for contrast"
    assert abs(centre - raw) * 100 == pytest.approx(0.0564, abs=5e-4), (
        "the shrinkage gap in percentage points"
    )
    # The centre sits strictly inside the published interval, above p̂ —
    # the direction Wilson shrinkage must take for p̂ < 0.5.
    assert lo < raw < centre < hi


def test_band_width_is_a_full_width_not_a_half_width():
    """Mixture algebra, spec §3.3.

        S_obs = (1-q)*S_mss + q*S_msi   =>   S_mss = (S_obs - q*S_msi)/(1-q)

    With only S_msi in [0,1] assumed, the extremes are (S_obs-q)/(1-q) and
    S_obs/(1-q); their difference is q/(1-q) and S_obs CANCELS. So the number
    is a full identification width, directly comparable to a sampling CI width,
    and it does not depend on the rate it is applied to.
    """
    from pds_break import bands

    q = bands.BOUND_UPPER
    expected = q / (1.0 - q) * 100.0
    assert abs(bands.BAND_WIDTH_PP_AT_BOUND - expected) < 1e-12

    widths = []
    for s_obs in (0.05, 0.292528, 0.5, 0.75, 0.95):
        wc = bands.identification_interval(s_obs, q)["worst_case"]
        # `lower` is the unclipped algebraic endpoint (S_obs - q)/(1 - q); the
        # clipped twin exists for display. Using the clipped one here would make
        # the width shrink at small S_obs and hide the cancellation.
        widths.append(round((wc["upper"] - wc["lower"]) * 100.0, 10))
        assert wc["equals_band_width_pp"] is True
    assert len(set(widths)) == 1, f"width must not depend on S_obs, got {widths}"
    assert abs(widths[0] - bands.BAND_WIDTH_PP_AT_BOUND) < 1e-9

    # The directional limb is narrower and must be declared NOT adopted: it is
    # conditional on a BRAF-confounded prior, so it cannot be the shipped band.
    dr = bands.identification_interval(0.292528, q)["directional"]
    assert dr["adopted"] is False
    assert dr["width_pp"] < bands.BAND_WIDTH_PP_AT_BOUND


def test_point_estimate_is_never_labelled_a_bound():
    """§3.3: 0.0500 is a point estimate and may not be cited as a bound; 0.0582
    is the only bound. Enforced on the dataclass field names, so the two cannot
    be conflated by a field that carries both words."""
    from pds_break import bands

    b = bands.CONTAMINATION_BAND
    fields = list(b.__dataclass_fields__)
    assert fields, "CONTAMINATION_BAND must be a dataclass with named fields"

    for name in fields:
        if name == "point_estimate_is_not_a_bound":
            continue  # the disclaimer itself, not a quantity
        holds_number = isinstance(getattr(b, name), (int, float)) and not isinstance(
            getattr(b, name), bool
        )
        if holds_number:
            assert not ("point" in name and "bound" in name), (
                f"field {name!r} conflates the point estimate with a bound"
            )

    assert b.point_estimate == 0.0500
    assert b.bound_upper == 0.0582
    assert b.bound_lower == 0.0428
    assert b.point_estimate_is_not_a_bound, "the disclaimer must ship with the number"
    assert b.n_pooled_trials == 4, "CAIRO, CAIRO2, COIN, FOCUS — 'three' is the citation defect"
    assert b.citation_defect_corrected
    assert (b.numerator, b.denominator) == (153, 3063)


def test_rounding_gap_is_published_not_hidden():
    """The canonical bound is the published 4-dp 0.0582, not the raw Wilson
    upper. The ~0.005 pp difference is disclosed rather than quietly absorbed."""
    from pds_break import bands

    r = bands.rounding_receipt()
    raw = bands.wilson_interval(153, 3063)[2]
    gap = abs(bands.band_width_pp(raw) - bands.BAND_WIDTH_PP_AT_BOUND)
    assert 0.004 < gap < 0.006
    assert r, "rounding_receipt() must publish the gap"


# ===========================================================================
# Primary stratum must re-derive from IPD, not be transcribed
# ===========================================================================


def test_primary_stratum_rederives_to_the_spec_numbers():
    pytest.importorskip("lifelines")
    from pds_break import derive

    d = derive.derive_primary_stratum()
    assert d.n == 176
    assert d.events == 160
    assert abs(d.median_pfs_days - 273.0) < 1e-9
    assert abs(d.s365 - 0.2925283186755346) < 1e-12
    assert abs(d.s365_ci_low - 0.22505784048952138) < 1e-12
    assert abs(d.s365_ci_high - 0.36309597093833007) < 1e-12


def test_backbone_hash_is_pinned():
    from pds_break import derive

    p = derive.backbone_path()
    h = hashlib.sha256(p.read_bytes()).hexdigest()
    assert h == derive.BACKBONE_SHA256


def test_negative_control_derivation_refuses_a_contaminated_backbone(tmp_path):
    """The forbidden sibling deposit must trigger a refusal, not a silent join.

    Both entry points are exercised: the disk loader AND a caller-supplied
    frame. If only the loader checked, anyone building a frame another way
    would double the cohort with no duplicate SUBJID to give it away.
    """
    pd = pytest.importorskip("pandas")
    from pds_break import derive

    df = pd.read_csv(derive.backbone_path())

    for col in ("trial", "source_file"):
        poisoned = df.copy()
        if col not in poisoned.columns:
            poisoned[col] = derive.DEPOSIT
        poisoned.loc[poisoned.index[0], col] = derive.FORBIDDEN_SIBLING_DEPOSIT

        with pytest.raises(derive.DerivationRefusal, match=derive.FORBIDDEN_SIBLING_DEPOSIT):
            derive.derive_primary_stratum(poisoned)

        p = tmp_path / f"poisoned_{col}.csv"
        poisoned.to_csv(p, index=False)
        with pytest.raises(derive.DerivationRefusal, match=derive.FORBIDDEN_SIBLING_DEPOSIT):
            derive.load_backbone(p, verify_hash=False)

    # And the clean frame still derives, so the guard is not simply always-on.
    assert derive.derive_primary_stratum(df).n == 176


def test_negative_control_derivation_refuses_a_substituted_backbone(tmp_path):
    """Hash pin, not filename pin: same name, one byte different, refused."""
    from pds_break import derive

    p = tmp_path / "crc_ipd_features_backbone_v5.csv"
    p.write_bytes(derive.backbone_path().read_bytes() + b"\n")
    with pytest.raises(derive.DerivationRefusal, match="sha256 mismatch"):
        derive.load_backbone(p)


# ===========================================================================
# §8 acceptance tests 1, 2, 3, 5, 6
# ===========================================================================


def test_acceptance_1_no_null_citability():
    from pds_break import store

    r = store.acceptance_test_1()
    assert r["null_citability_rows"] == 0
    assert r["rows"] >= 5
    assert store.ACCEPTANCE_1_SQL.strip().lower().startswith("select count(*)")


def test_negative_control_acceptance_1_registry_rejects_null_citability():
    from pds_break import store

    reg = copy.deepcopy(store.registry())
    victim = next(iter(reg))
    reg[victim]["may_be_cited_as_a_benchmark"] = None
    with pytest.raises(store.RegistryViolation):
        store._validate(reg)


def _all_payloads():
    """Every §4 endpoint payload, plus every per-stratum payload."""
    from pds_break import service, spec

    out = {
        "list_strata": service.list_strata(),
        "contamination_band": service.contamination_band(),
        "receipted_nulls": service.receipted_nulls(),
        "policy": service.policy(),
    }
    for sid in service.store.registry():
        out[f"stratum:{sid}"] = service.get_stratum(sid)
        out[f"band:{sid}"] = service.get_stratum_band(sid)
    return out


def test_acceptance_2_every_payload_carries_all_six_mandatory_flags():
    from pds_break import spec

    payloads = _all_payloads()
    assert len(payloads) >= 14
    for name, p in payloads.items():
        for k in spec.MANDATORY_FLAG_KEYS:
            assert k in p, f"{name} is missing top-level {k}"
        assert p["msi_matched"] is False, name
        assert p["population_unselected_for_defining_variable"] is True, name
        assert p["is_control_arm"] is False, name
        assert p["dosed_patients_in_index_trial"] == 0, name
        assert p["read_level"] in ("central", "investigator"), name
        assert isinstance(p["landmark_selected"], bool), name


def test_acceptance_3_withdrawn_stratum_returns_a_refusal_not_a_number():
    from pds_break import service, spec

    p = service.get_stratum(spec.WITHDRAWN_ETS_STRATUM_ID)
    ref = p["refusal"]
    assert ref["may_be_cited_as_a_benchmark"] is False
    assert ref["renderable_as_headline"] is False
    assert ref["reason"], "a refusal without a reason is a 404 with better manners"
    assert "200" in ref["http_status_rationale"]

    row = p["stratum"]
    assert row.get("may_be_cited_as_a_benchmark") is False
    assert row.get("s365") is None
    for forbidden in ("rate", "proportion", "numerator", "ets_rate", "responders"):
        assert row.get(forbidden) is None
    blob = json.dumps(p)
    assert "21.25" not in blob, "the withdrawn value must not travel in the payload"
    assert "0.2125" not in blob
    # 0.2125 x 80 = 17. The numerator is as reconstructible as the rate, so it
    # must not appear as a value anywhere in the payload either.
    def _numeric_values(o):
        if isinstance(o, dict):
            for v in o.values():
                yield from _numeric_values(v)
        elif isinstance(o, list):
            for v in o:
                yield from _numeric_values(v)
        elif isinstance(o, (int, float)) and not isinstance(o, bool):
            yield float(o)

    vals = set(_numeric_values(p))
    assert 17.0 not in vals, "the withdrawn numerator must not travel either"
    assert 21.25 not in vals and 0.2125 not in vals


def test_acceptance_5_one_band_width_everywhere():
    from pds_break import bands

    seen = set()
    for name, p in _all_payloads().items():
        for w in _find_key(p, "band_width_pp"):
            assert abs(w - 6.1797) < 1e-3, f"{name}: {w}"
            seen.add(round(w, 10))
    assert len(seen) == 1, f"more than one band width in circulation: {seen}"
    assert abs(bands.BAND_WIDTH_PP_AT_BOUND - 6.1797) < 1e-3


def _find_key(obj, key):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key and isinstance(v, (int, float)):
                yield float(v)
            else:
                yield from _find_key(v, key)
    elif isinstance(obj, list):
        for v in obj:
            yield from _find_key(v, key)


def test_acceptance_6_no_payload_composes_a_break_arm_with_a_pds_stratum():
    """The index trial dosed 0 patients. Any payload that put a BreAK arm and a
    PDS stratum in one structure would be a two-arm comparison by implication."""
    from pds_break import service

    for name, p in _all_payloads().items():
        comp = p.get("two_arm_composition")
        assert comp is not None, f"{name} does not declare its composition"
        assert comp.get("permitted") is False, name
        assert comp.get("rule"), f"{name} declares no rule"

        # Scan the payload MINUS the prohibition itself. The rule sentence
        # necessarily contains "hazard ratio"; a scanner that trips on its own
        # prohibition would force the prohibition to be deleted to go green.
        rest = {k: v for k, v in p.items() if k != "two_arm_composition"}
        blob = json.dumps(rest).lower()
        for token in ("break_arm", "experimental_arm", "hazard_ratio", "arm_b"):
            assert token not in blob, f"{name} leaks {token}"
        assert p["dosed_patients_in_index_trial"] == 0, (
            f"{name}: a second arm cannot exist in a trial that dosed nobody"
        )


def test_acceptance_6_no_route_can_return_both():
    """Structural, not just data-level: no /pds route accepts a BreAK id."""
    from routers import signals

    pds_routes = [r for r in signals.router.routes if "/pds" in getattr(r, "path", "")]
    assert pds_routes
    for r in pds_routes:
        params = set(getattr(r, "param_convertors", {}) or {})
        assert not (params & {"arm", "arm_id", "break_id", "trial_arm"}), r.path


# ===========================================================================
# Acceptance test 4 — the scoped retired-label grep
# ===========================================================================

RETIRED_LABEL_PATTERN = r"(^|[^0-9.])(57\.3|0\.732|21\.25)([^0-9]|$)|TRUE_DENOMINATOR"

#: Documents that RECORD the withdrawal are the reason the labels are retired.
#: They are exempt; nothing else is.
GREP_EXEMPT = (
    "docs/PDS_BREAK_INTEGRATION_SPEC.md",
    "AUDIT_2026-08_HEX.md",
    "backend/routers/test_audit_remediation.py",
)

#: `backend/data/` and the GENIE matrices are DATA. `457.3`, `1757.3`, `-0.732`
#: are values in a measurement column, not assertions of a withdrawn result.
#: Scoping them out is what makes this grep signal rather than noise.
GREP_EXCLUDE_PREFIX = (
    "backend/data/",
    "datasets/genie_r20/crc_tmb_matrix",
    "zeta/session",
)

#: The one structural carve-out: `spec.RETIRED_LABELS` is the machine-readable
#: withdrawal registry, so it necessarily contains every retired token. It is
#: exempted by its AST line span, recomputed on every run — NOT by filename.
#: Move a retired numeral one line below the assignment and the grep catches it.
WITHDRAWAL_REGISTRY_FILE = "backend/pds_break/spec.py"
WITHDRAWAL_REGISTRY_NAME = "RETIRED_LABELS"


def _withdrawal_registry_lines() -> set[int]:
    src = (_REPO / WITHDRAWAL_REGISTRY_FILE).read_text()
    for n in ast.walk(ast.parse(src)):
        tgt = None
        if isinstance(n, ast.AnnAssign):
            tgt = n.target
        elif isinstance(n, ast.Assign) and len(n.targets) == 1:
            tgt = n.targets[0]
        if isinstance(tgt, ast.Name) and tgt.id == WITHDRAWAL_REGISTRY_NAME:
            return set(range(n.lineno, (n.end_lineno or n.lineno) + 1))
    raise AssertionError(f"{WITHDRAWAL_REGISTRY_NAME} not found in {WITHDRAWAL_REGISTRY_FILE}")


def test_the_withdrawal_registry_holds_only_withdrawal_records():
    """The carve-out is only safe if every entry inside it is a record of a
    withdrawal rather than a live claim about a quantity."""
    from pds_break import spec

    assert len(spec.RETIRED_LABELS) >= 6
    for e in spec.RETIRED_LABELS:
        assert set(e) >= {"token", "label", "status"}, e
        assert e["status"], e
        assert re.search(
            r"withdraw|retired|dead|false|superseded", e["status"], re.I
        ), f"entry is not phrased as a withdrawal: {e}"
    tokens = {e["token"] for e in spec.RETIRED_LABELS}
    assert {"57.3", "0.732", "21.25", "TRUE_DENOMINATOR"} <= tokens


def test_the_registry_carve_out_is_bounded_to_the_assignment():
    """Guard the guard: the exemption is a line span, and it must not have
    grown to swallow the module."""
    span = _withdrawal_registry_lines()
    total = len((_REPO / WITHDRAWAL_REGISTRY_FILE).read_text().splitlines())
    assert 5 <= len(span) <= 120, f"registry span is {len(span)} lines"
    assert len(span) < total * 0.5, "the carve-out has eaten half the module"


def test_acceptance_4_no_live_assertion_of_a_retired_label():
    hits = []
    registry_span = _withdrawal_registry_lines()
    exts = {".py", ".ts", ".tsx", ".json", ".md", ".yaml", ".yml", ".sql"}
    for root in ("backend", "datasets", "scripts", "docs"):
        base = _REPO / root
        if not base.exists():
            continue
        for f in base.rglob("*"):
            if not f.is_file() or f.suffix not in exts or "node_modules" in f.parts:
                continue
            rel = str(f.relative_to(_REPO))
            if rel in GREP_EXEMPT or rel.startswith(GREP_EXCLUDE_PREFIX):
                continue
            try:
                txt = f.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for i, line in enumerate(txt.splitlines(), 1):
                if rel == WITHDRAWAL_REGISTRY_FILE and i in registry_span:
                    continue
                if re.search(RETIRED_LABEL_PATTERN, line):
                    hits.append(f"{rel}:{i}: {line.strip()[:110]}")
    assert not hits, (
        "live assertion(s) of a withdrawn label. A test pinning a withdrawn "
        "value must be DELETED, not updated:\n" + "\n".join(hits)
    )


def test_negative_control_acceptance_4_registry_carve_out_does_not_leak(tmp_path):
    """A retired numeral one line past the registry must still be caught."""
    src = (_REPO / WITHDRAWAL_REGISTRY_FILE).read_text().splitlines()
    span = _withdrawal_registry_lines()
    just_after = max(span) + 1
    assert just_after <= len(src)
    smuggled = "ETS_RATE = 21.25  # smuggled in right below the registry"
    assert re.search(RETIRED_LABEL_PATTERN, smuggled)
    assert just_after not in span, "line after the registry must not be exempt"


def test_negative_control_acceptance_4_grep_would_catch_a_reintroduction(tmp_path):
    for probe in ("ets_rate = 21.25", "TRUE_DENOMINATOR = 80", "hr = 0.732", "orr 57.3%"):
        assert re.search(RETIRED_LABEL_PATTERN, probe), probe
    for benign in ("value 457.3", "n = 1757.3", "beta -0.7321 se", "0.05823"):
        assert not re.search(RETIRED_LABEL_PATTERN, benign), benign


def test_retired_labels_are_enumerated_in_the_spec_module():
    from pds_break import spec

    assert len(spec.RETIRED_LABELS) >= 6


# ===========================================================================
# Route wiring — /pds/* must precede the catch-all
# ===========================================================================


#: `.path` on a registered route carries the router prefix, so the comparison
#: below is against the served URL, not the decorator argument.
ROUTER_PREFIX = "/api/signals"
SPEC_MANDATED_ROUTES = (
    "/pds/strata",
    "/pds/strata/{stratum_id}",
    "/pds/strata/{stratum_id}/band",
    "/pds/contamination_band",
    "/pds/nulls",
)


def test_pds_routes_precede_the_catch_all():
    """Starlette matches in registration order. `/{slug:path}` swallows every
    `/pds/*` URL if it is registered first, and the failure looks like a data
    bug rather than a routing bug."""
    from routers import signals

    paths = [getattr(r, "path", "") for r in signals.router.routes]
    catch_all = max(i for i, p in enumerate(paths) if "{slug:path}" in p)
    pds = [i for i, p in enumerate(paths) if "/pds" in p]
    assert pds, "no /pds routes registered"
    assert max(pds) < catch_all, f"catch-all at {catch_all} shadows /pds at {pds}"


def test_the_five_spec_mandated_routes_exist():
    from routers import signals

    paths = {getattr(r, "path", "") for r in signals.router.routes}
    for required in SPEC_MANDATED_ROUTES:
        assert f"{ROUTER_PREFIX}{required}" in paths, required


def test_pds_routes_are_read_only():
    """§4: the surface is read-only. A POST/PUT/PATCH/DELETE on /pds would be a
    write path into a registry whose whole purpose is that it cannot be edited
    into agreeing with a headline."""
    from routers import signals

    for r in signals.router.routes:
        p = getattr(r, "path", "")
        if "/pds" not in p:
            continue
        methods = set(getattr(r, "methods", set()) or set())
        assert methods <= {"GET", "HEAD", "OPTIONS"}, f"{p} exposes {sorted(methods)}"


@pytest.fixture()
def pds_client(monkeypatch):
    """A TestClient with the API key present on the live config singleton.

    `config.cfg` snapshots the environment at import time, so merely setting the
    env var yields 'Graph API key not configured on server' and every route
    assertion below silently degrades into a 401 check.

    Patched with `setattr` on the singleton rather than `importlib.reload`:
    reloading rebinds `config.cfg` to a NEW object while every already-imported
    router keeps the old one, so sibling suites that patch `cfg` end up patching
    a different instance than the one their router reads. That is cross-file
    test contamination, and it is invisible when each file is run alone.
    """
    fastapi_testclient = pytest.importorskip("fastapi.testclient")
    from fastapi import FastAPI

    from config import cfg
    from routers import signals

    key = API_KEY_HEADER["X-Zeta-Api-Key"]
    monkeypatch.setenv("ZETA_GRAPH_API_KEY", key)
    monkeypatch.setattr(cfg, "ZETA_GRAPH_API_KEY", key, raising=False)

    app = FastAPI()
    app.include_router(signals.router)
    yield fastapi_testclient.TestClient(app)


def test_withdrawn_stratum_is_200_not_404(pds_client):
    from pds_break import spec

    url = f"{ROUTER_PREFIX}/pds/strata/{spec.WITHDRAWN_ETS_STRATUM_ID}"
    r = pds_client.get(url, headers=API_KEY_HEADER)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["refusal"]["may_be_cited_as_a_benchmark"] is False
    assert body["refusal"]["renderable_as_headline"] is False
    assert body["msi_matched"] is False
    assert body["stratum"]["s365"] is None

    r404 = pds_client.get(f"{ROUTER_PREFIX}/pds/strata/NOT_A_STRATUM", headers=API_KEY_HEADER)
    assert r404.status_code == 404, (
        "a stratum that does not exist is a 404; a stratum that exists and is "
        "withdrawn is a 200 refusal. Collapsing the two loses the distinction."
    )


def test_every_spec_mandated_route_serves_over_http(pds_client):
    """Registration is not service. Hit all five and check the §3.2 flags
    survive serialisation."""
    from pds_break import spec

    served = {
        "/pds/strata": None,
        "/pds/strata/{stratum_id}": spec.PRIMARY_STRATUM_ID,
        "/pds/strata/{stratum_id}/band": spec.PRIMARY_STRATUM_ID,
        "/pds/contamination_band": None,
        "/pds/nulls": None,
    }
    for template, sid in served.items():
        url = ROUTER_PREFIX + template.replace("{stratum_id}", sid or "")
        r = pds_client.get(url, headers=API_KEY_HEADER)
        assert r.status_code == 200, f"{url}: {r.status_code} {r.text[:200]}"
        body = r.json()
        for k in spec.MANDATORY_FLAG_KEYS:
            assert k in body, f"{url} dropped {k} on the wire"


# ===========================================================================
# 176 vs 177 — the note must ship WITH its bound, and not drift
# ===========================================================================


def test_discrepancy_receipt_matches_a_live_recomputation():
    pd = pytest.importorskip("pandas")
    from pds_break import discrepancy

    stored = json.loads(discrepancy.RECEIPT_PATH.read_text())
    live = discrepancy.compute_bound()
    for k in (
        "candidate_pool_n",
        "admissible_resolutions",
        "s365_min_over_admissible",
        "s365_max_over_admissible",
        "s365_max_abs_delta_pp",
    ):
        a, b = stored.get(k), live.get(k)
        if isinstance(a, float) or isinstance(b, float):
            assert abs(float(a) - float(b)) < 1e-9, f"{k} drifted: {a} vs {b}"
        else:
            assert a == b, f"{k} drifted: {a} vs {b}"


def test_discrepancy_is_bounded_far_below_the_band_and_the_ci():
    """The interrogation, not a shrug: the unresolved subject moves S(365) by
    at most ~0.18 pp — 34x smaller than the contamination band and 76x smaller
    than the sampling CI. It is real, it is quantified, and it is not the
    binding uncertainty."""
    from pds_break import bands, discrepancy

    live = discrepancy.compute_bound()
    delta = live["s365_max_abs_delta_pp"]
    assert 0.0 < delta < 0.25
    assert bands.BAND_WIDTH_PP_AT_BOUND / delta > 30
    assert live["admissible_resolutions"] > 1, (
        "if this ever becomes 1 the subject IS identifiable and the note should "
        "be replaced by the resolution"
    )


# ===========================================================================
# Receipted nulls — no estimate, no imputation, no proxy
# ===========================================================================


def test_receipted_nulls_admit_nothing():
    from pds_break import nulls

    assert len(nulls.NULLS) >= 3
    for n in nulls.NULLS:
        key = n["field"]
        assert n["admits_estimate"] is False, key
        assert n["admits_imputation"] is False, key
        assert n["admits_proxy"] is False, key
        assert n["reason_code"], key
        # A receipted null states what was searched. "Not available" without a
        # denominator is indistinguishable from "we did not look".
        search = n.get("search") or {}
        assert search, f"{key}: no search receipt"
        counts = [v for v in search.values() if isinstance(v, int) and v > 0]
        assert counts, f"{key}: search receipt states no denominator"


def test_the_msi_null_is_corroborated_in_a_second_independent_corpus():
    """§7 forbids inventing MSI. The strength of that refusal rests on the null
    being structural in two corpora that share no pipeline, not sparse in one."""
    from pds_break import nulls

    msi = next(n for n in nulls.NULLS if "MSI" in n["field"])
    s = msi["search"]
    assert s["raw_value_hits"] > 0, "there WERE candidate hits"
    assert s["surviving_adjudication"] == 0, "and none survived adjudication"
    assert s["unscanned"] == 0, "the search must be exhaustive, not a sample"
    corr = msi["corroboration"]
    assert "GENIE" in corr["independent_corpus"]
    assert "24,109" in corr["finding"] or "24109" in corr["finding"]


def test_forbidden_operations_are_enumerated_machine_readably():
    from pds_break import spec

    ops = json.dumps(spec.FORBIDDEN_OPERATIONS).lower()
    for banned in ("imputation", "propensity", "pool", "concordance"):
        assert banned in ops, banned


# ===========================================================================
# Front end — the refusal is structural, not cosmetic
# ===========================================================================

FE = _REPO / "artifacts" / "zetabridge" / "src"
PDS_API_TS = FE / "lib" / "pdsApi.ts"
PDS_PAGE_TSX = FE / "pages" / "pds-comparator.tsx"


def test_frontend_files_exist():
    assert PDS_API_TS.exists() and PDS_PAGE_TSX.exists()


def test_frontend_headline_accepts_only_citable_strata():
    src = PDS_PAGE_TSX.read_text()
    m = re.search(r"function Headline\(\{[^}]*\}\s*:\s*\{([^}]*)\}", src, re.S)
    assert m, "Headline signature not found"
    assert "CitableStratum" in m.group(1)
    assert "RefusedStratum" not in m.group(1)


def test_frontend_survival_figure_cannot_take_two_series():
    """Acceptance test 6 at the component level: if the prop is one series, a
    two-arm figure is not expressible."""
    src = PDS_PAGE_TSX.read_text()
    m = re.search(r"function SurvivalFigure\(\{[^}]*\}\s*:\s*\{(.*?)\}\)", src, re.S)
    assert m, "SurvivalFigure signature not found"
    sig = m.group(1)
    assert "SurvivalSeries[]" not in sig and "Array<SurvivalSeries>" not in sig
    assert "SurvivalSeries" in sig


def test_frontend_read_level_is_not_optional():
    src = PDS_API_TS.read_text()
    m = re.search(r"interface SurvivalSeries\s*\{(.*?)\}", src, re.S)
    assert m
    assert re.search(r"read_level\s*:", m.group(1)), "read_level must be required"
    assert not re.search(r"read_level\?\s*:", m.group(1))


def test_frontend_has_no_snapshot_fallback():
    """signalsApi.ts falls back to a baked snapshot when the API is down. For
    PDS that would serve stale numbers as live ones."""
    src = PDS_API_TS.read_text()
    assert "snapshot" not in src.lower() or "no snapshot fallback" in src.lower()
    assert "PdsBackendUnavailable" in src


NUMERIC_FIELDS = ("s365", "s365_ci_low", "s365_ci_high", "events", "median_pfs_days")

#: Positive control for the runtime strip: a citable row must come back intact.
_CITABLE_PROBE = {
    "stratum_id": "PRIME_309_KRASMUT_FOLFOX_RANDOMISED",
    "may_be_cited_as_a_benchmark": True,
    "read_level": "central",
    "n": 176,
    "events": 160,
    "s365": 0.2925283186755346,
    "s365_ci_low": 0.22505784048952138,
    "s365_ci_high": 0.36309597093833007,
    "median_pfs_days": 273.0,
}


def test_frontend_deletes_numeric_fields_from_refused_rows():
    src = PDS_API_TS.read_text()
    assert "NUMERIC_FIELDS" in src
    for f in NUMERIC_FIELDS:
        assert f in src
    assert re.search(r"delete\s+\(?", src), "refused rows must be stripped at runtime too"


NODE_BIN = next(
    (p for p in ("/workspace/bin/node", "/usr/bin/node", "/usr/local/bin/node") if Path(p).exists()),
    None,
)
TSC_LIB = _REPO / "node_modules" / "typescript" / "lib" / "typescript.js"


@pytest.mark.skipif(
    NODE_BIN is None or not TSC_LIB.exists(), reason="node/typescript not available"
)
def test_frontend_refusal_strip_actually_runs(tmp_path):
    """Execute normaliseStratum() against a real refused payload and prove the
    numerics are gone at RUNTIME, not just absent from the type."""
    from pds_break import service, spec

    payload = service.get_stratum(spec.WITHDRAWN_ETS_STRATUM_ID)["stratum"]
    row = dict(payload)
    # Inject numerics the backend refuses to send, to prove the client strips
    # them even if a future backend regresses.
    row.update({"s365": 0.2125, "events": 17, "median_pfs_days": 56.0,
                "s365_ci_low": 0.1, "s365_ci_high": 0.3})

    driver = tmp_path / "drive.js"
    driver.write_text(
        f"""
const ts = require({str(TSC_LIB)!r});
const fs = require('fs');
let src = fs.readFileSync({str(PDS_API_TS)!r}, 'utf8');
// `import.meta` is a syntax error outside an ES module and Vite is not in the
// loop here. Substitute an empty env; the code under test only reads it for a
// base URL, and this driver never performs a fetch.
src = src.split('import.meta.env').join('({{}})');
if (src.indexOf('import.meta') !== -1) {{
  throw new Error('unhandled import.meta remains in the source under test');
}}
const out = ts.transpileModule(src, {{compilerOptions:{{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}}}).outputText;
const mod = {{exports:{{}}}};
new Function('exports','require','module', out)(mod.exports, ()=>({{}}), mod);
if (typeof mod.exports.normaliseStratum !== 'function') {{
  throw new Error('normaliseStratum is not exported; nothing to test');
}}
const row = {json.dumps(row)};
const norm = mod.exports.normaliseStratum(row);
const citable = mod.exports.normaliseStratum({json.dumps(_CITABLE_PROBE)});
console.log(JSON.stringify({{norm: norm, citable: citable}}));
"""
    )
    res = subprocess.run([NODE_BIN, str(driver)], capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stderr[-3000:]
    out = json.loads(res.stdout.strip().splitlines()[-1])

    norm = out["norm"]
    for f in NUMERIC_FIELDS:
        assert f not in norm, f"{f} survived normaliseStratum on a refused row"
    assert norm.get("may_be_cited_as_a_benchmark") is False

    # Positive control: the same function must NOT strip a citable row, or the
    # test above would pass on a stub that deletes everything unconditionally.
    citable = out["citable"]
    assert citable.get("may_be_cited_as_a_benchmark") is True
    assert citable.get("s365") == _CITABLE_PROBE["s365"]
    assert citable.get("events") == _CITABLE_PROBE["events"]


# ===========================================================================
# S-2 (second defect) — the TMB read, and the measurement-level refusal
#
# The S-2 tests above prove the Immunoscore proxy is gone. These prove the
# builder that ships the receipt actually reads data, and that the receipt's
# refusal is measured rather than declared.
# ===========================================================================

S14_DIR = _REPO / "scripts" / "s14"
TMB_MEASURE_SCRIPT = S14_DIR / "measure_tmb_cross_assay_comparability.py"
TMB_PLOT_SCRIPT = S14_DIR / "plot_tmb_cross_assay_comparability.py"
TMB_MATRIX = GENIE_DIR / "crc_tmb_matrix.csv"
TMB_RECEIPT_JSON = GENIE_DIR / "tmb_cross_assay_comparability.json"
TMB_RECEIPT_MD = GENIE_DIR / "TMB_NOT_COMPARABLE.md"
TMB_FIGURE_PNG = GENIE_DIR / "figures" / "s2_tmb_panel_size_confound.png"

# Columns that do not exist in the matrix. Reading either one is the defect.
ABSENT_TMB_COLUMNS = ("pTMB", "TMB")
# The column that does.
LIVE_TMB_COLUMN = "tmb_mut_per_mb"


def _load_s14_module(name: str, path: Path):
    """Import an S-14 script by path with scripts/s14 on sys.path.

    measure_* imports build_enrichment_matrix as a sibling, so the directory
    has to be importable, not just the file.
    """
    if str(S14_DIR) not in sys.path:
        sys.path.insert(0, str(S14_DIR))
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def tmb_receipt():
    assert TMB_RECEIPT_JSON.exists(), f"missing {TMB_RECEIPT_JSON.name}"
    return json.loads(TMB_RECEIPT_JSON.read_text())


def test_s2_the_builder_no_longer_reads_columns_that_do_not_exist():
    """The original defect: row.get("pTMB") / row.get("TMB") on a matrix whose
    value columns are `tmb` and `tmb_mut_per_mb`. Both branches were dead, so
    the builder wrote zero rows and exited 0, and every 'measured' count in the
    receipt was measured over an empty table."""
    tree = ast.parse(ENRICH_BUILDER.read_text())
    bad = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and node.args[0].value in ABSENT_TMB_COLUMNS
        ):
            bad.append((node.args[0].value, getattr(node, "lineno", None)))
    assert not bad, f"builder reads column(s) absent from the matrix: {bad}"

    header = TMB_MATRIX.read_text().splitlines()[0].split(",")
    for col in ABSENT_TMB_COLUMNS:
        assert col not in header, (
            f"{col!r} now exists in the matrix; this test encodes that it does not, "
            "so re-derive the read rather than deleting the guard"
        )
    assert LIVE_TMB_COLUMN in header


def test_s2_the_value_column_is_pinned_to_a_constant_not_a_literal():
    """A literal inside the loop is what let the column drift unnoticed."""
    src = ENRICH_BUILDER.read_text()
    tree = ast.parse(src)
    assigns = {
        t.id: n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Assign)
        for t in n.targets
        if isinstance(t, ast.Name)
    }
    assert "TMB_VALUE_COLUMN" in assigns
    assert isinstance(assigns["TMB_VALUE_COLUMN"], ast.Constant)
    assert assigns["TMB_VALUE_COLUMN"].value == LIVE_TMB_COLUMN
    assert "REQUIRED_TMB_COLUMNS" in assigns


def test_s2_the_ptmb_assay_label_is_gated_on_the_guardant_flag():
    """`pTMB_assay` names a GuardantOMNI plasma assay. The old code applied it
    to whichever column happened to parse, which is how 8707/8708 rows of
    tissue TMB got a plasma label."""
    mod = _load_s14_module("_s2_builder_gate", ENRICH_BUILDER)
    flag, assay = mod.GUARDANT_FLAG_COLUMN, mod.TMB_ASSAY_ID_COLUMN
    plasma_name, tissue_name = "PROV-GUARDANT360-V1", "MSK-IMPACT505"

    # Truth table. The plasma label requires the boolean flag and the assay
    # identifier to agree; either one alone is a claim the corpus does not
    # support, and is refused rather than resolved in the convenient direction.
    cases = {
        (("True", plasma_name)): (mod.SOURCE_PLASMA, False),
        (("False", tissue_name)): (mod.SOURCE_TISSUE, False),
        (("False", plasma_name)): (mod.SOURCE_UNRESOLVED, True),
        (("True", tissue_name)): (mod.SOURCE_UNRESOLVED, True),
    }
    for (flag_value, assay_value), expected in cases.items():
        got = mod._resolve_tmb_source({flag: flag_value, assay: assay_value})
        assert got == expected, f"{flag_value}/{assay_value} -> {got}, expected {expected}"

    # The string 'False' must not parse as true; that bug is how a tissue row
    # acquires a plasma label in the first place.
    assert mod._is_truthy("False") is False
    assert mod._is_truthy("true") is True

    # And against the real corpus: no row earns the plasma label, because the
    # only plasma-named rows carry a flag that contradicts the name.
    labels = {}
    with open(TMB_MATRIX, newline="") as fh:
        for row in csv.DictReader(fh):
            source, _conflict = mod._resolve_tmb_source(row)
            labels[source] = labels.get(source, 0) + 1
    assert labels.get(mod.SOURCE_PLASMA, 0) == 0, (
        f"{labels[mod.SOURCE_PLASMA]} rows were labelled plasma, but every "
        "plasma-named assay in this corpus is flagged tissue"
    )
    assert labels.get(mod.SOURCE_UNRESOLVED, 0) > 0, (
        "the corpus contains plasma-named rows flagged tissue; if none are "
        "unresolved the conflict is being silently resolved"
    )


@pytest.mark.slow
def test_s2_the_builder_writes_rows_against_the_real_matrix(tmp_path):
    """The anti-vacuity test. `immunoscore_proxy_rows_measured: 0` is only
    evidence if there were rows that could have carried a proxy."""
    (tmp_path / "crc_tmb_matrix.csv").write_bytes(TMB_MATRIX.read_bytes())
    (tmp_path / "enrichment_model_v1_feed.json").write_bytes(
        (GENIE_DIR / "enrichment_model_v1_feed.json").read_bytes()
    )
    env = dict(os.environ, GENIE_DATA_DIR=str(tmp_path))
    res = subprocess.run(
        [sys.executable, str(S14_DIR / "build_enrichment_matrix.py")],
        capture_output=True, text=True, env=env, timeout=600,
    )
    assert res.returncode == 0, res.stderr[-4000:]
    receipt = json.loads((tmp_path / "patient_selection_enrichment_v1.QUARANTINE.json").read_text())
    counts = receipt["measured_counts"]
    assert counts["n_rows"] > 0, "builder still writes an empty table"
    assert counts["tmb_sample_rows_parsed"] > counts["tmb_patients_after_collapse"] > 0
    assert counts["immunoscore_proxy_columns_present"] == []
    assert counts["immunoscore_proxy_rows_measured"] == 0
    # This corpus carries no GuardantOMNI plasma assay, so the plasma label
    # must be unreachable rather than merely absent.
    assert counts["TMB_SOURCE_pTMB_assay"] == 0
    assert receipt["cross_assay_comparability"]["admits_threshold_across_assays"] is False


def test_negative_control_s2_builder_fails_loud_on_schema_drift(tmp_path):
    """Removing the value column must fail the build, not silently empty it."""
    import csv as _csv

    with open(TMB_MATRIX) as f:
        reader = _csv.DictReader(f)
        cols = [c for c in reader.fieldnames if c != LIVE_TMB_COLUMN]
        rows = [next(reader) for _ in range(200)]
    with open(tmp_path / "crc_tmb_matrix.csv", "w", newline="") as f:
        w = _csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({c: r[c] for c in cols})
    (tmp_path / "enrichment_model_v1_feed.json").write_bytes(
        (GENIE_DIR / "enrichment_model_v1_feed.json").read_bytes()
    )
    env = dict(os.environ, GENIE_DATA_DIR=str(tmp_path))
    res = subprocess.run(
        [sys.executable, str(S14_DIR / "build_enrichment_matrix.py")],
        capture_output=True, text=True, env=env, timeout=300,
    )
    assert res.returncode != 0, "schema drift exited 0"
    assert "FAIL-LOUD" in res.stderr and LIVE_TMB_COLUMN in res.stderr
    # It must refuse rather than substitute `tmb`, which is 1e6x smaller.
    assert "1e6" in res.stderr or "mut/base" in res.stderr


# ---------------------------------------------------------------------------
# The measurement-level refusal
# ---------------------------------------------------------------------------


def test_s2_comparability_artifacts_are_present(tmb_receipt):
    assert TMB_RECEIPT_MD.exists()
    assert TMB_FIGURE_PNG.exists() and TMB_FIGURE_PNG.stat().st_size > 20_000
    assert tmb_receipt["source_matrix"] == TMB_MATRIX.name
    # The receipt must be tied to the bytes it was computed from.
    assert tmb_receipt["source_matrix_sha256"] == _file_sha256_hex(TMB_MATRIX)


def _file_sha256_hex(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def test_s2_the_comparability_receipt_is_reproducible(tmb_receipt):
    """Recompute from the checked-in matrix and compare. A receipt nobody can
    regenerate is a claim, not a measurement."""
    mod = _load_s14_module("_s2_measure", TMB_MEASURE_SCRIPT)
    fresh = mod.build_receipt(TMB_MATRIX)
    a = fresh["marginal_and_variance"]
    b = tmb_receipt["marginal_and_variance"]
    for key in (
        "n_samples",
        "n_samples_positive",
        "n_assays",
        "n_assays_in_variance_decomposition",
        "spearman_rho_panel_genes_vs_tmb",
        "ols_slope_log10_tmb_on_log10_panel_genes",
        "between_assay_variance_fraction",
        "icc1",
        "pooled_fraction_at_or_above_retired_cut",
    ):
        assert a[key] == b[key], f"{key}: recomputed {a[key]!r} != shipped {b[key]!r}"
    assert a["by_panel_size_stratum"] == b["by_panel_size_stratum"]
    assert (
        fresh["within_institution_controls"]["controls"]
        == tmb_receipt["within_institution_controls"]["controls"]
    )


def test_s2_the_confound_is_large_enough_to_matter(tmb_receipt):
    """Pin the direction and the order of magnitude, not a fragile digit."""
    core = tmb_receipt["marginal_and_variance"]
    assert core["spearman_rho_panel_genes_vs_tmb"] < -0.25, "TMB should fall with panel size"
    assert core["between_assay_variance_fraction"] > 0.50
    assert core["icc1"] > 0.50
    # Steeper than a pure denominator effect: small panels inflate the numerator
    # too, which is why no single divisor repairs the column.
    assert core["ols_slope_log10_tmb_on_log10_panel_genes"] < core["pure_denominator_slope"]

    strata = core["by_panel_size_stratum"]
    fr = [s["fraction_at_or_above_retired_cut"] for s in strata.values()]
    assert max(fr) - min(fr) > 0.5, "the retired cut must not be flat across panel size"
    # Monotone decreasing in panel size.
    assert fr == sorted(fr, reverse=True), f"non-monotone across panel size: {fr}"


def test_s2_the_within_institution_control_holds(tmb_receipt):
    """Case mix is held fixed by design here; only the panel changes."""
    wic = tmb_receipt["within_institution_controls"]
    assert wic["n_centers_running_multiple_eligible_assays"] >= 5
    assert wic["max_ratio_across_centers"] > 50.0
    assert wic["n_centers_with_ratio_at_least_10x"] >= 3

    worst = wic["controls"][0]
    assert worst["high_fraction_at_or_above_retired_cut"] > 0.9
    assert worst["low_fraction_at_or_above_retired_cut"] < 0.1
    assert worst["mann_whitney"]["p_value_log10"] < -20.0
    assert worst["mann_whitney"]["tie_corrected"] is True


def test_s2_the_dose_response_is_present_and_could_have_failed(tmb_receipt):
    """The falsifiable step. If the within-centre gap did not scale with the
    within-centre panel-size gap, the panel-size account would be wrong and
    this would belong back with case mix."""
    dr = tmb_receipt["within_institution_controls"]["dose_response"]
    assert dr["slope"] > 0.5, "gap does not scale with panel-size gap"
    assert dr["pearson_r"] > 0.5
    assert dr["spearman_rho"] > 0.5

    nc = dr["internal_negative_control"]
    assert nc["n_centers"] >= 3
    # Centres running two similarly sized panels must not show the extreme gap.
    assert nc["max_median_ratio_among_similar_panels"] < 10.0
    assert (
        nc["max_median_ratio_among_similar_panels"]
        < tmb_receipt["within_institution_controls"]["max_ratio_across_centers"] / 10.0
    )


def test_s2_a_second_scale_error_is_reported_not_folded_into_the_first(tmb_receipt):
    """Equal-size panels that still disagree cannot be a panel-size effect.
    Reporting them separately is what stops this becoming a correction factor."""
    dr = tmb_receipt["within_institution_controls"]["dose_response"]
    eq = dr["equal_panel_size_pairs"]
    for pair in eq:
        assert pair["median_ratio"] > 1.0
        assert pair["panel_genes"]
    assert "not one divisor" in dr["residual_note"]


def test_s2_the_receipt_refuses_rescaling_rather_than_offering_a_correction(tmb_receipt):
    """The failure mode this artifact must not enable: 'we measured the bias,
    so now we can divide it out'."""
    core = tmb_receipt["marginal_and_variance"]
    assert core["admits_threshold_across_assays"] is False
    inadmissible = " ".join(tmb_receipt["inadmissible_uses"]).lower()
    for phrase in ("fixed mut/mb threshold", "pooling", "rescaling"):
        assert phrase in inadmissible, f"missing refusal: {phrase}"
    assert "immunoscore" in inadmissible
    admissible = " ".join(tmb_receipt["admissible_uses"]).lower()
    assert "within-assay" in admissible
    assert "does not expire" in tmb_receipt["why_this_is_stronger_than_the_audit_argument"]


def test_s2_the_receipt_states_the_aggregate_is_not_broken(tmb_receipt):
    """Anti-overclaim. The corpus median matches published MSS CRC, so this is
    a per-assay scale error, not a uniformly corrupted column. Saying so is
    what keeps the finding honest."""
    phys = tmb_receipt["physical_plausibility"]
    lo, hi = phys["published_mss_crc_median_range"]
    assert lo <= phys["corpus_median_mut_per_mb"] <= hi
    assert phys["corpus_median_inside_published_range"] is True
    # And the tail is still impossible.
    assert phys["max_mutations_per_base"] > 0.01
    assert phys["n_samples_at_or_above_implausibility_threshold"] > 0


@pytest.mark.slow
def test_negative_control_s2_the_confound_detector_clears_a_comparable_column():
    """The decisive control for this whole artifact.

    Permute TMB values across assays. That destroys any real assay effect while
    preserving the marginal distribution, the panel-size column and the sample
    sizes exactly. If the detector still reported a large between-assay share
    and a strong negative rho, it would be measuring the shape of the data
    rather than the confound, and every number in the receipt would be
    uninterpretable.
    """
    import csv as _csv
    import random

    mod = _load_s14_module("_s2_measure_nc", TMB_MEASURE_SCRIPT)
    rows = mod.load_rows(TMB_MATRIX)
    observed = mod._measure_cross_assay_comparability(rows)

    # Permute within the positive rows only. Nine assays in this corpus emit a
    # zero for every one of their samples and carry no measurement at all (see
    # the structurally_absent_measurements block of the receipt), so they are
    # absent from every statistic that takes a logarithm. Shuffling across the
    # zeros too would move a positive value into one of those assays and change
    # the assay set the null is computed over, making null and observed
    # incomparable by construction rather than by evidence.
    rng = random.Random(20260810)
    positive_idx = [i for i, r in enumerate(rows) if r["value"] > 0]
    values = [rows[i]["value"] for i in positive_idx]
    rng.shuffle(values)
    permuted = [dict(r) for r in rows]
    for i, v in zip(positive_idx, values):
        permuted[i]["value"] = v
    null = mod._measure_cross_assay_comparability(permuted)

    assert null["n_samples"] == observed["n_samples"]
    assert null["n_assays"] == observed["n_assays"], (
        "the permutation changed the assay set, so the null is not comparable "
        "to the observed statistic"
    )

    assert abs(null["spearman_rho_panel_genes_vs_tmb"]) < 0.05, (
        f"rho survives permutation ({null['spearman_rho_panel_genes_vs_tmb']}): the "
        "statistic is not measuring an assay effect"
    )
    assert null["between_assay_variance_fraction"] < 0.05
    assert abs(null["icc1"]) < 0.05
    # And the observed values must be far outside that null.
    assert observed["between_assay_variance_fraction"] > 10 * max(
        null["between_assay_variance_fraction"], 1e-4
    )
    # The retired cut becomes flat across panel size once the link is broken.
    null_fr = [s["fraction_at_or_above_retired_cut"] for s in null["by_panel_size_stratum"].values()]
    obs_fr = [
        s["fraction_at_or_above_retired_cut"] for s in observed["by_panel_size_stratum"].values()
    ]
    assert (max(null_fr) - min(null_fr)) < 0.10
    assert (max(obs_fr) - min(obs_fr)) > 5 * (max(null_fr) - min(null_fr))
    _ = _csv  # imported for parity with the sibling drift control


def test_s2_the_markdown_note_reports_the_same_numbers_as_the_json(tmb_receipt):
    """A prose note that drifts from its own receipt is worse than no note."""
    md = TMB_RECEIPT_MD.read_text()
    core = tmb_receipt["marginal_and_variance"]
    wic = tmb_receipt["within_institution_controls"]
    for token in (
        str(core["spearman_rho_panel_genes_vs_tmb"]),
        str(core["ols_slope_log10_tmb_on_log10_panel_genes"]),
        str(core["icc1"]),
        str(wic["max_ratio_across_centers"]),
        tmb_receipt["source_matrix_sha256"],
    ):
        assert token in md, f"{token} present in JSON but not in TMB_NOT_COMPARABLE.md"
    assert f"{100 * core['between_assay_variance_fraction']:.1f}%" in md
