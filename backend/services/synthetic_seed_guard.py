"""
Synthetic-seed production guard — audit finding S-4.

WHAT THE AUDIT FOUND
--------------------
Two code paths generate synthetic data with `random.*` and write it into stores
that the deployed package serves from:

  1. `backend/data/biotech/seed_biotech.py::seed_biotech_tables`
     — "All data is synthetic but structurally faithful to real research
       schemas" (module docstring), `random.seed(42)`, writes TCGA-shaped
       tables (`tcga_clinical`, `genomic_variants`, `hrd_scores`,
       `drug_responses`, `synthetic_lethality`) into `cfg.DUCKDB_PATH`.
  2. `backend/legacy_app.py::_seed_duckdb`
     — `reporting.revenue` / `reporting.customers` built from
       `random.randint` / `random.choice` / `random.uniform`.

and `backend/federation/zeta_store.py` asserts, in prose only, that the seeded
DuckDB "is never touched or conflated with these live stores". That invariant
was enforced nowhere.

WHAT THIS MODULE DOES
---------------------
Three mechanisms, in increasing order of bluntness:

  A. `refuse_in_production(seed_id)` — a decorator applied AT each synthetic
     seeder. Calling a decorated seeder under `ENV=production` raises
     `SyntheticSeedInProduction`. This is the load-bearing control: it is
     non-bypassable and it fires at the write, not at boot.

  B. `enforce_no_synthetic_seeds_in_production()` — a BOOT guard. For every
     registered seeder it checks, statically (AST, no import required), that
     the decorator from (A) is still attached. A seeder that ships in a
     production package WITHOUT the decorator is a boot-time hard failure.
     This is what makes (A) impossible to quietly delete.

  C. `assert_live_store_not_conflated()` — converts the `zeta_store.py`
     docstring into a test: the invariant sentence must still be present, and
     the module's EXECUTABLE code (docstrings excluded) must contain no
     reference to the seeded DuckDB. Prose that no code enforces is not a
     control; this makes it one.

The boot guard is SATISFIABLE two ways — delete the synthetic seeder from the
deployed package, or decorate it. It is deliberately NOT satisfiable by an
environment variable. There is no bypass flag, by design: an escape hatch on a
"do not serve synthetic data as real" control is the defect, not the fix.

Env:
  ENV / ENVIRONMENT — "production" | "prod" activates the refusals.
                      Anything else (default "development") is permissive.
"""

from __future__ import annotations

import ast
import functools
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

_BACKEND = Path(__file__).resolve().parents[1]
_REPO_ROOT = _BACKEND.parent

#: Marker attribute stamped onto a decorated seeder. The boot guard looks for
#: the decorator statically; this attribute is the runtime counterpart.
NEUTRALIZED_ATTR = "__zeta_synthetic_seed__"

#: Name the boot guard greps for in the decorator list of each registered
#: seeder. Renaming the decorator without updating this constant is itself a
#: boot-time failure, which is the intent.
DECORATOR_NAME = "refuse_in_production"

PRODUCTION_ENV_VALUES = frozenset({"production", "prod"})

AUDIT_FINDING = "S-4"


class SyntheticSeedInProduction(RuntimeError):
    """A synthetic data generator was invoked, or shipped unguarded, in production."""


class LiveStoreConflationError(RuntimeError):
    """`zeta_store.py` no longer honours its own no-conflation invariant."""


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SyntheticSeed:
    """One code path that fabricates data and writes it to a served store."""

    seed_id: str
    artifact: str  # repo-relative source file
    qualname: str  # function that performs the write
    writes_to: str  # the store a caller could mistake for real
    generators: Tuple[str, ...]  # the pseudo-random calls that make it synthetic
    provenance: str  # which audit line named it
    fix: str

    @property
    def path(self) -> Path:
        return _REPO_ROOT / self.artifact


SYNTHETIC_SEEDS: Tuple[SyntheticSeed, ...] = (
    SyntheticSeed(
        seed_id="biotech_tcga_demo",
        artifact="backend/data/biotech/seed_biotech.py",
        qualname="seed_biotech_tables",
        writes_to="cfg.DUCKDB_PATH :: tcga_clinical, genomic_variants, hrd_scores, "
        "drug_responses, synthetic_lethality",
        generators=("random.seed(42)", "random.choice", "random.uniform", "uuid.uuid4"),
        provenance="AUDIT_2026-08_HEX.md S-4 (named)",
        fix="delete backend/data/biotech/seed_biotech.py from the deployed package, "
        "or keep @refuse_in_production('biotech_tcga_demo') attached",
    ),
    SyntheticSeed(
        seed_id="legacy_reporting_duckdb",
        artifact="backend/legacy_app.py",
        qualname="_seed_duckdb",
        writes_to='DuckDB :: "reporting"."revenue", "reporting"."customers"',
        generators=("random.randint", "random.choice", "random.uniform"),
        provenance="AUDIT_2026-08_HEX.md S-4 (named, lines 1385-1410)",
        fix="delete _seed_duckdb and its call site at backend/legacy_app.py, "
        "or keep @refuse_in_production('legacy_reporting_duckdb') attached",
    ),
    SyntheticSeed(
        seed_id="legacy_catalog_demo",
        artifact="backend/legacy_app.py",
        qualname="_seed_demo_data",
        writes_to="SQL catalog store :: CatalogEntry rows + lineage edges",
        generators=("hardcoded fictional catalogs: lakehouse_iceberg, s3://zetabridge/raw/*",),
        provenance="found while implementing S-4; same defect class, not in the audit text",
        fix="delete _seed_demo_data and its call site at backend/legacy_app.py, "
        "or keep @refuse_in_production('legacy_catalog_demo') attached",
    ),
)

SEEDS_BY_ID: Dict[str, SyntheticSeed] = {s.seed_id: s for s in SYNTHETIC_SEEDS}


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


def current_env(env_value: Optional[str] = None) -> str:
    if env_value is not None:
        return env_value.strip().lower()
    raw = os.environ.get("ENV") or os.environ.get("ENVIRONMENT") or "development"
    return raw.strip().lower()


def is_production(env_value: Optional[str] = None) -> bool:
    return current_env(env_value) in PRODUCTION_ENV_VALUES


# ---------------------------------------------------------------------------
# (A) call-site refusal
# ---------------------------------------------------------------------------


def refuse_in_production(seed_id: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorate a synthetic data generator so it cannot run in production.

    The decorated callable carries ``__zeta_synthetic_seed__ = seed_id`` so the
    runtime half of the boot guard can confirm it, and the *decorator itself*
    is what the static half of the boot guard greps for.
    """

    def _decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(fn)
        def _wrapped(*args: Any, **kwargs: Any) -> Any:
            if is_production():
                entry = SEEDS_BY_ID.get(seed_id)
                raise SyntheticSeedInProduction(
                    f"[{AUDIT_FINDING}] refusing to run synthetic seeder {seed_id!r} "
                    f"({fn.__module__}.{fn.__qualname__}) under ENV={current_env()!r}. "
                    f"It fabricates data with {', '.join(entry.generators) if entry else 'random.*'} "
                    f"and writes it to {entry.writes_to if entry else 'a served store'}. "
                    f"Fix: {entry.fix if entry else 'remove the seeder from the deployed package'}."
                )
            return fn(*args, **kwargs)

        setattr(_wrapped, NEUTRALIZED_ATTR, seed_id)
        return _wrapped

    return _decorate


# ---------------------------------------------------------------------------
# (B) boot guard — static verification that (A) is still attached
# ---------------------------------------------------------------------------


def _decorators_on(tree: ast.Module, qualname: str) -> Optional[List[str]]:
    """Return the decorator source-ish names on the top-level def `qualname`.

    Returns None when no such function exists in the module (i.e. the seeder
    has been deleted, which satisfies the guard).
    """
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == qualname:
            names: List[str] = []
            for dec in node.decorator_list:
                names.append(ast.dump(dec))
            return names
    return None


def inspect_seed(entry: SyntheticSeed) -> Dict[str, Any]:
    """Static, import-free status of one registered synthetic seeder."""
    out: Dict[str, Any] = {
        "seed_id": entry.seed_id,
        "artifact": entry.artifact,
        "qualname": entry.qualname,
        "writes_to": entry.writes_to,
        "generators": list(entry.generators),
        "provenance": entry.provenance,
        "artifact_present": entry.path.exists(),
        "definition_present": False,
        "neutralized_static": False,
        "neutralized_runtime": None,
        "fix": entry.fix,
    }
    if not out["artifact_present"]:
        # Deleted from the package. Nothing to serve, nothing to guard.
        out["neutralized_static"] = True
        out["reason"] = "artifact absent from package"
        return out

    try:
        tree = ast.parse(entry.path.read_text(encoding="utf-8"), filename=str(entry.path))
    except SyntaxError as exc:  # pragma: no cover - a broken file is its own alarm
        out["reason"] = f"could not parse {entry.artifact}: {exc}"
        return out

    decs = _decorators_on(tree, entry.qualname)
    if decs is None:
        out["neutralized_static"] = True
        out["reason"] = f"{entry.qualname} no longer defined in {entry.artifact}"
        return out

    out["definition_present"] = True
    # ast.dump() of `@refuse_in_production("biotech_tcga_demo")` renders as
    #   Call(func=Name(id='refuse_in_production', ...), args=[Constant(value='biotech_tcga_demo')])
    # so requiring BOTH the decorator name and the exact seed_id in the dump
    # rejects a decorator that was re-pointed at a different seed.
    out["neutralized_static"] = any(DECORATOR_NAME in d and entry.seed_id in d for d in decs)
    if not out["neutralized_static"]:
        out["reason"] = (
            f"{entry.qualname} is defined in {entry.artifact} but carries no "
            f"@{DECORATOR_NAME}({entry.seed_id!r}) decorator"
        )

    # Runtime confirmation only if the module is ALREADY imported. We never
    # force an import from a guard: importing legacy_app has side effects.
    import sys

    for mod in list(sys.modules.values()):
        fn = getattr(mod, entry.qualname, None) if mod is not None else None
        if fn is not None and callable(fn):
            marker = getattr(fn, NEUTRALIZED_ATTR, None)
            if marker is not None:
                out["neutralized_runtime"] = marker == entry.seed_id
                break
    return out


def audit_synthetic_seeds() -> Dict[str, Any]:
    """Full status report. Never raises. Safe to attach to /health."""
    rows = [inspect_seed(e) for e in SYNTHETIC_SEEDS]
    unguarded = [r["seed_id"] for r in rows if not r["neutralized_static"]]
    return {
        "audit_finding": AUDIT_FINDING,
        "env": current_env(),
        "is_production": is_production(),
        "registered": len(rows),
        "unguarded": unguarded,
        "shipping_in_package": [r["seed_id"] for r in rows if r["definition_present"]],
        "seeds": rows,
    }


def enforce_no_synthetic_seeds_in_production(env_value: Optional[str] = None) -> Dict[str, Any]:
    """Boot guard. Raises `SyntheticSeedInProduction` when a registered synthetic
    seeder ships in a production package without the call-site refusal attached.

    Returns the receipt on success so it can be surfaced by /health.
    """
    report = audit_synthetic_seeds()
    if env_value is not None:
        report["env"] = current_env(env_value)
        report["is_production"] = is_production(env_value)

    if report["is_production"] and report["unguarded"]:
        detail = "\n".join(
            f"  - {r['seed_id']}: {r.get('reason', 'unguarded')}\n"
            f"      writes_to: {r['writes_to']}\n"
            f"      generators: {', '.join(r['generators'])}\n"
            f"      fix: {r['fix']}"
            for r in report["seeds"]
            if not r["neutralized_static"]
        )
        raise SyntheticSeedInProduction(
            f"[{AUDIT_FINDING}] {len(report['unguarded'])} synthetic seeder(s) ship unguarded "
            f"in a production package (ENV={report['env']!r}):\n{detail}\n"
            "There is no environment-variable bypass for this guard, by design."
        )
    report["status"] = "ok"
    return report


# ---------------------------------------------------------------------------
# (C) the zeta_store docstring, as a test
# ---------------------------------------------------------------------------

ZETA_STORE_ARTIFACT = "backend/federation/zeta_store.py"

#: The prose claim. If someone deletes the claim, the invariant is gone and we
#: want to know; if someone keeps the claim but violates it, likewise.
ZETA_STORE_INVARIANT_SENTENCE = "is never touched or conflated with these live stores"

#: Tokens that must not appear in zeta_store's EXECUTABLE code (docstrings and
#: comments are exempt — the docstring is where the claim legitimately lives).
CONFLATION_TOKENS: Tuple[str, ...] = (
    "seed_biotech",
    "biotech.duckdb",
    "data/biotech",
    "seed_biotech_tables",
)


def _docstring_node_ids(tree: ast.AST) -> set:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None)
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                ids.add(id(body[0].value))
    return ids


def assert_live_store_not_conflated() -> Dict[str, Any]:
    """Executable form of the `zeta_store.py` no-conflation docstring.

    Raises `LiveStoreConflationError` if the claim has been deleted, or if the
    module's executable code touches the seeded DuckDB it claims never to touch.
    """
    path = _REPO_ROOT / ZETA_STORE_ARTIFACT
    if not path.exists():
        raise LiveStoreConflationError(f"{ZETA_STORE_ARTIFACT} is missing; invariant unverifiable")

    src = path.read_text(encoding="utf-8")
    # The claim is wrapped across source lines ("...and is never\ntouched or
    # conflated..."), so compare on whitespace-normalised text. A reflow of the
    # docstring must not be able to silently retire the invariant.
    normalised = " ".join(src.split())
    if " ".join(ZETA_STORE_INVARIANT_SENTENCE.split()) not in normalised:
        raise LiveStoreConflationError(
            f"{ZETA_STORE_ARTIFACT} no longer states its no-conflation invariant "
            f"({ZETA_STORE_INVARIANT_SENTENCE!r}). Restore the claim or delete this test "
            "deliberately — do not let the invariant lapse silently."
        )

    tree = ast.parse(src, filename=str(path))
    doc_ids = _docstring_node_ids(tree)
    violations: List[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in doc_ids:
            for tok in CONFLATION_TOKENS:
                if tok in node.value:
                    violations.append(f"string literal line {node.lineno}: {tok!r}")
        elif isinstance(node, ast.Attribute):
            for tok in CONFLATION_TOKENS:
                if tok in node.attr:
                    violations.append(f"attribute line {node.lineno}: {node.attr}")
        elif isinstance(node, ast.Name):
            for tok in CONFLATION_TOKENS:
                if tok in node.id:
                    violations.append(f"name line {node.lineno}: {node.id}")
        elif isinstance(node, ast.alias):
            for tok in CONFLATION_TOKENS:
                if tok in (node.name or ""):
                    violations.append(f"import line: {node.name}")
        elif isinstance(node, ast.ImportFrom):
            for tok in CONFLATION_TOKENS:
                if tok in (node.module or ""):
                    violations.append(f"import-from line {node.lineno}: {node.module}")

    if violations:
        raise LiveStoreConflationError(
            f"[{AUDIT_FINDING}] {ZETA_STORE_ARTIFACT} claims the seeded DuckDB "
            f"{ZETA_STORE_INVARIANT_SENTENCE}, but its executable code references it:\n  "
            + "\n  ".join(sorted(set(violations)))
        )

    return {
        "artifact": ZETA_STORE_ARTIFACT,
        "invariant": ZETA_STORE_INVARIANT_SENTENCE,
        "status": "enforced",
        "tokens_checked": list(CONFLATION_TOKENS),
    }


__all__ = [
    "AUDIT_FINDING",
    "CONFLATION_TOKENS",
    "DECORATOR_NAME",
    "LiveStoreConflationError",
    "NEUTRALIZED_ATTR",
    "PRODUCTION_ENV_VALUES",
    "SEEDS_BY_ID",
    "SYNTHETIC_SEEDS",
    "SyntheticSeed",
    "SyntheticSeedInProduction",
    "ZETA_STORE_ARTIFACT",
    "ZETA_STORE_INVARIANT_SENTENCE",
    "assert_live_store_not_conflated",
    "audit_synthetic_seeds",
    "current_env",
    "enforce_no_synthetic_seeds_in_production",
    "inspect_seed",
    "is_production",
    "refuse_in_production",
]
