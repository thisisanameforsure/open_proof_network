"""The gate's command line: one codebase, three invocations (D-4; F00-R11).

    python -m opn_gate.cli pregate --graph <graph-checkout> --node <id> [--sign KEY] ...

``gate/pregate.sh`` wraps ``pregate``. Exit codes: 0 pass · 1 fail · 3 bounced · 2 usage or
internal error before a verdict existed. Every run that reaches the pipeline writes
``verdict.json`` and ``attestation.json`` and prints the verdict summary as JSON on stdout, so an
agent can parse it and self-correct (D-27).
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from opn_gate import (
    admit,
    attestation,
    bounce,
    cache,
    carried,
    clock,
    close,
    closing,
    closure,
    config,
    curator,
    defs,
    exhibits,
    explainers,
    fidelity,
    footprints,
    glosses,
    import_build,
    intake,
    layout,
    ledger,
    lemma_backfill,
    models,
    modes,
    node_imports,
    objectstore,
    outline,
    outline_graph,
    pair_proof_check,
    paths,
    pipeline,
    postmerge,
    products,
    qa,
    qa_rerun,
    review_job,
    review_lean,
    review_open,
    sandbox,
    scaffold,
    schemas,
    sections,
    signed,
    signer,
    source_fetch,
    steward,
    toolchain,
    writeup,
)
from opn_gate import graph as graphmod
from opn_gate import records as recordsmod
from opn_gate import submission as submissionmod
from opn_gate.diagnostic import Diagnostic
from opn_gate.paths import Change, Claim
from opn_gate.steps import hole_proofs
from opn_gate.steps.base import RunContext
from opn_gate.steps.hazards import HazardsStep, StatementStep
from opn_gate.steps.toolchain_step import ToolchainStep

GATE_DIR = Path(__file__).resolve().parents[1]

log = logging.getLogger("opn_gate")

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_ERROR = 2
EXIT_BOUNCED = 3


class CliError(Exception):
    """A problem with the invocation itself, reported before any verdict exists."""


#: The curator's commands (F08-R9 to R12): what one of them refuses is answered as
#: ``{"ok": false, "refused": ...}`` and exit 1, whichever module raised it.
CURATOR_COMMANDS: frozenset[str] = frozenset(
    {
        "revise",
        "consolidate",
        "status",
        "shelve",
        "missing-library",
        "intake",
        "fidelity",
        "qa",
        "evidence",
        "steward",
        "explainer",
        "gloss",
        "writeup",
    }
)
#: What a curator command refuses on: a record that does not satisfy its schema, a statement the
#: scaffold cannot take, a graph that does not derive. Anywhere else these are exit 2.
_REFUSALS: tuple[type[Exception], ...] = (
    schemas.SchemaError,
    scaffold.ScaffoldError,
    graphmod.GraphError,
    intake.IntakeError,
    fidelity.FidelityError,
    qa.QaError,
    steward.StewardError,
    explainers.ExplainerError,
    glosses.GlossError,
    writeup.WriteupError,
)
#: The gate's own error family, plus the OS's for a flag file that cannot be read: an input or
#: environment problem, reported on stderr as exit 2 — never a traceback (conventions §5; F08-Q18).
_ENVIRONMENT_ERRORS: tuple[type[Exception], ...] = (
    *_REFUSALS,
    signer.SignerError,
    sandbox.SandboxError,
    toolchain.ToolchainError,
    toolchain.ToolchainMissingError,
    postmerge.GraphWriteError,
    OSError,
)
DATE_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def positive_int(text: str) -> int:
    """An argparse type for a count with a lower bound of one (F08-R11: K below 1 makes D-33's
    attempt threshold vacuous)."""
    try:
        value = int(text)
    except ValueError:
        msg = f"{text!r} is not an integer"
        raise argparse.ArgumentTypeError(msg) from None
    if value < 1:
        msg = f"must be at least 1, got {value}"
        raise argparse.ArgumentTypeError(msg)
    return value


def build_parser() -> argparse.ArgumentParser:  # noqa: PLR0915 — one statement per flag
    parser = argparse.ArgumentParser(prog="opn-gate", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    pre = sub.add_parser("pregate", help="run gate steps 1, 2 and 4-8 locally on one node")
    pre.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    pre.add_argument("--node", required=True, help="the claimed node id")
    pre.add_argument("--target", help="target id (inferred when the graph has exactly one)")
    pre.add_argument("--base", default=None, help="git ref to diff against (default: HEAD)")
    pre.add_argument("--sign", type=Path, metavar="KEY", help="sign with this SSH private key")
    pre.add_argument("--model", help="model used, as declared (D-23)")
    pre.add_argument("--harness", help="harness used, as declared (D-23)")
    pre.add_argument("--out", type=Path, help="output directory (default: a fresh temp dir)")
    pre.add_argument("--install", action="store_true", help="let elan install the pinned toolchain")
    pre.add_argument("--no-diff", action="store_true", help="skip the diff (bare tree, no git)")

    rep = sub.add_parser("reproduce", help="replay a merged commit inside the step-3 image (D-5)")
    rep.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    rep.add_argument("--commit", required=True, help="the commit to reproduce")
    rep.add_argument(
        "--node",
        required=True,
        help="the node the commit proved, or a hole its partial made proved (F32-R6)",
    )
    rep.add_argument("--target", help="target id (inferred when the graph has exactly one)")
    rep.add_argument("--compare", type=Path, help="committed attestation to compare against")
    rep.add_argument(
        "--allow-network-mismatch",
        action="store_true",
        help="run from a network checkout other than the spec's pin; the result is never "
        "identical (F07-T65)",
    )
    _add_sandbox_args(rep)

    fpr = sub.add_parser(
        "footprints",
        help="measure the merged proofs attested before attestation/v6 (F08-T27), in the sandbox",
    )
    fpr.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    fpr.add_argument("--commit", default="HEAD", help="the graph commit to measure (default HEAD)")
    fpr.add_argument("--target", required=True)
    _add_sandbox_args(fpr)

    lbf = sub.add_parser(
        "lemmas-backfill",
        help="write the lemma edges of partials merged before D-12 v3.38 (F08-T41), in the sandbox",
    )
    lbf.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    lbf.add_argument("--target", required=True)
    _add_sandbox_args(lbf)
    pal = sub.add_parser(
        "export-palomar",
        help="write one resolved target as a wrapper repository in Palomar's shape (F25-R8); "
        "--check elaborates, replays and judges it at the graph's pin (R11)",
    )
    pal.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    pal.add_argument("--commit", default="HEAD", help="the graph commit to export (default HEAD)")
    pal.add_argument("--target", required=True)
    pal.add_argument("--out", type=Path, help="output directory (default: a fresh temp dir)")
    pal.add_argument(
        "--licence",
        help="the graph's licence as an SPDX id, for a graph commit with no root LICENSE yet "
        "(F25-Q15; recorded in opn-export.json as supplied by flag)",
    )
    pal.add_argument("--check", action="store_true", help="run the local check at the pin (R11)")
    pal.add_argument(
        "--classification",
        help="arxiv codes and MSC codes as `math.NT:11J72,11B25`, for a rehearsal on a target "
        "whose "
        "record carries none (recorded in opn-export.json as supplied by flag; the record is the "
        "curator's to classify, F25-R4)",
    )
    pal.add_argument("--install", action="store_true", help="let elan install the pinned toolchain")

    prt = sub.add_parser(
        "palomar-port",
        help="port an exported wrapper to the registry's toolchain and judge it with lake "
        "comparator (F25-R12); the Challenge is frozen, proof bodies may be repaired between runs",
    )
    prt.add_argument(
        "project", type=Path, help="the exported wrapper (export-palomar --out/<package>)"
    )
    prt.add_argument("--toolchain", default="leanprover/lean4:v4.35.0-rc2")
    prt.add_argument("--mathlib-rev", default="v4.35.0-rc2")
    prt.add_argument("--skip-update", action="store_true", help="keep the manifest as it is")
    prt.add_argument(
        "--repairs",
        type=Path,
        default=None,
        help="a directory mirroring the wrapper: each file replaces the export's before the build "
        "(proof bodies only; Challenge.lean is refused; an optional <file>.before.sha256 sidecar "
        "names the exported file it was written against), recorded in port-report.json (Q34)",
    )
    prt.add_argument("--timeout", type=float, default=3600.0, help="seconds per step")

    otl = sub.add_parser(
        "outline",
        help="extract the outline of every merged proof artifact that has none (F19-R5, R6), "
        "in the sandbox",
    )
    otl.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    otl.add_argument("--commit", default="HEAD", help="the graph commit to read (default HEAD)")
    which = otl.add_mutually_exclusive_group(required=True)
    which.add_argument("--target", help="outline this target's artifacts")
    which.add_argument("--all", action="store_true", help="outline every target's artifacts")
    otl.add_argument(
        "--dest",
        type=Path,
        help="where targets/<id>/outlines/ are written (default: the graph checkout itself)",
    )
    _add_sandbox_args(otl)

    cls = sub.add_parser(
        "close",
        help="close every node whose inputs are proved, kernel-joined in the sandbox, and write "
        "its closure record (F28-T9)",
    )
    cls.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    cls.add_argument("--commit", default="HEAD", help="the graph commit to read (default HEAD)")
    which_cls = cls.add_mutually_exclusive_group(required=True)
    which_cls.add_argument("--target", help="close this target's nodes")
    which_cls.add_argument("--all", action="store_true", help="close every target's nodes")
    _add_sandbox_args(cls)

    gate = sub.add_parser("gate", help="the authoritative run on a pull request (gate.yml)")
    gate.add_argument("--graph", required=True, type=Path, help="checkout at the PR merge commit")
    gate.add_argument("--base", required=True, help="the pull request's base sha")
    gate.add_argument("--head", default="HEAD", help="the commit to check (default HEAD)")
    gate.add_argument("--target", required=True)
    gate.add_argument("--node", required=True)
    gate.add_argument("--pr-body-file", required=True, type=Path)
    _add_sandbox_args(gate)

    post = sub.add_parser("postmerge", help="re-derive on the merge commit; record step 9")
    post.add_argument("--graph", required=True, type=Path)
    post.add_argument("--commit", required=True, help="the merge commit")
    post.add_argument("--pr", required=True, type=int, help="the merged pull request number")
    post.add_argument(
        "--review-kind",
        required=True,
        choices=[
            "tutorial",
            "pr-approval",
            "certificate",
            "provenance",
            "intermediate",
            "calibration",
        ],
        help="what satisfies step 9 for this node, or why it is not asked (D-4 v3.11, v3.20)",
    )
    post.add_argument("--reviewer", help="the approving non-author reviewer (pr-approval)")
    post.add_argument("--review-reference", help="certificate id or registry reference")
    # F07-R6 (F11-T4): a merged partial's holes become child nodes in the checkout, for the
    # bot commit to carry. Asked for explicitly, so the graph's workflow passes it only in
    # partial mode and an older pin, which does not know the flag, is never handed it (F08-Q8).
    post.add_argument(
        "--apply-partial",
        action="store_true",
        help="after a passing partial, create its hole children and file the assembly (F07-R6)",
    )
    post.add_argument(
        "--pr-body-file", type=Path, help="the pull request body: the pseudonym for the children"
    )
    post.add_argument("--author", help="the pull request's author, for a hand-opened one")
    post.add_argument(
        "--approval-body-file",
        type=Path,
        action="append",
        default=[],
        help="an approving review's body; a waived proof needs one naming the waiver (F02-R9)",
    )
    post.add_argument("--target", required=True)
    post.add_argument("--node", required=True)
    _add_sandbox_args(post)

    cls = sub.add_parser("classify", help="what kind of pull request this is (F07-R3)")
    cls.add_argument("--graph", required=True, type=Path, help="checkout at the PR merge commit")
    cls.add_argument("--base", required=True, help="the pull request's base sha")
    cls.add_argument("--head", default="HEAD", help="the commit to classify (default HEAD)")
    cls.add_argument(
        "--author",
        help="the login that opened the pull request; curator mode needs it listed in "
        "curators.json (F08-R8). Default: OPN_PR_AUTHOR from the environment",
    )

    for add_parsers in (
        _add_graph_tool_parsers,
        _add_curator_parsers,
        _add_intake_parsers,
        _add_qa_parsers,
        _add_cache_parsers,
        _add_import_build_parser,
        _add_gloss_parsers,
    ):
        add_parsers(sub)

    sign = sub.add_parser("sign", help="sign an attestation with the gate key from the environment")
    sign.add_argument("--attestation", required=True, type=Path)
    sign.add_argument("--public-key", required=True, type=Path, help="keys/gate.pub to verify")
    sign.add_argument("--out", required=True, type=Path)
    return parser


def _add_graph_tool_parsers(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """The graph-side tools that are not proof runs: admission (F08), exhibits (F08), step 6
    alone (F02) and the products (F03)."""
    exh = sub.add_parser("exhibits", help="elaborate the Lean exhibits an append carries (F08)")
    exh.add_argument("--graph", required=True, type=Path, help="checkout at the PR merge commit")
    exh.add_argument("--base", required=True, help="the pull request's base sha")
    exh.add_argument("--head", default="HEAD", help="the commit to check (default HEAD)")
    exh.add_argument("--out", type=Path, help="work directory (default: a fresh temp dir)")
    exh.add_argument("--install", action="store_true", help="let elan install the pinned toolchain")
    exh.add_argument("--sandbox", action="store_true", help="elaborate inside the step-3 image")
    exh.add_argument("--image", help="sandbox image tag (default: built from gate/Dockerfile)")
    exh.add_argument("--no-build", action="store_true", help="fail if the image is not present")

    pp = sub.add_parser(
        "pair-proofs",
        help="judge the pair-proof record a pull request adds, in the step-3 sandbox (F26-T17)",
    )
    pp.add_argument("--graph", required=True, type=Path, help="checkout at the PR merge commit")
    pp.add_argument("--base", required=True, help="the pull request's base sha")
    pp.add_argument("--head", default="HEAD", help="the commit to check (default HEAD)")
    pp.add_argument("--out", type=Path, help="work directory (default: a fresh temp dir)")
    pp.add_argument("--install", action="store_true", help="let elan install the pinned toolchain")
    pp.add_argument("--sandbox", action="store_true", help="elaborate inside the step-3 image")
    pp.add_argument("--image", help="sandbox image tag (default: built from gate/Dockerfile)")
    pp.add_argument("--no-build", action="store_true", help="fail if the image is not present")

    feed = sub.add_parser(
        "palomar-feed",
        help="read the Palomar registry's feed, match entries to targets by problem number and "
        "report candidates (F25-R14); --propose writes unsigned literature proposals into "
        "--out, --drift compares every registration record with the registry; nothing is "
        "written to the graph",
    )
    feed.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    feed.add_argument(
        "--snapshot", type=Path, help="read a saved recent.json instead of the registry"
    )
    feed.add_argument(
        "--propose", action="store_true", help="write a literature/v2 proposal per candidate"
    )
    feed.add_argument("--contributor", help="the proposals' contributor (with --propose)")
    feed.add_argument("--out", type=Path, help="where the proposals are written (with --propose)")
    feed.add_argument(
        "--drift", action="store_true", help="compare registration records with the registry"
    )

    adm = sub.add_parser("admit", help="may this node directory enter the graph? (F08-R1)")
    adm.add_argument("node_dir", type=Path, help="targets/<target>/nodes/<id> in a graph checkout")
    adm.add_argument("--out", type=Path, help="work directory (default: a fresh temp dir)")
    adm.add_argument("--install", action="store_true", help="let elan install the pinned toolchain")
    adm.add_argument(
        "--sandbox",
        action="store_true",
        help="elaborate inside the step-3 image, as the authoritative gate must (F08-R2, C9)",
    )
    adm.add_argument("--image", help="sandbox image tag (default: built from gate/Dockerfile)")
    adm.add_argument("--no-build", action="store_true", help="fail if the image is not present")

    haz = sub.add_parser("hazards", help="run step 6 alone on a node directory (F02-R7)")
    haz.add_argument("node_dir", type=Path, help="targets/<target>/nodes/<id> in a graph checkout")
    haz.add_argument("--out", type=Path, help="work directory (default: a fresh temp dir)")
    haz.add_argument("--install", action="store_true", help="let elan install the pinned toolchain")

    prod = sub.add_parser("products", help="regenerate the merge products (F03; D-35)")
    prod.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    prod.add_argument("--commit", default="HEAD", help="the commit the products render (git)")
    prod.add_argument("--out", type=Path, help="write here instead of into the checkout")
    prod.add_argument("--no-meta", action="store_true", help="do not rewrite META.yaml status")
    # F11-R6: a Mathlib-pinned target's tag scan runs inside the step-3 image (C9), chosen by
    # the spec like every other sandboxed run (F10-Q10); these two only override that choice.
    prod.add_argument("--image", help="sandbox image tag for the tag scan (default: from the spec)")
    prod.add_argument("--no-build", action="store_true", help="fail if the image is not present")
    prod.add_argument(
        "--claims-url",
        help="the service's GET /claims.json; refreshes claims.json, keeping the committed "
        "snapshot if the service is unreachable (F05-R10)",
    )


def _add_curator_parsers(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """The curator's commands (F08-R9 to R12) and the post-merge ledger writer (F08-R13)."""

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
        p.add_argument("--target", help="target id (inferred when the graph has exactly one)")
        p.add_argument("--author", required=True, help="the curator's pseudonym, on the record")
        p.add_argument("--date", help="UTC timestamp of the act (default: now)")
        p.add_argument(
            "--branch",
            help="also create this git branch and commit what was written, ready for a curator "
            "pull request (F08-R8)",
        )

    rev = sub.add_parser("revise", help="version a defective statement (F08-R9; D-8)")
    common(rev)
    rev.add_argument("node_id", help="the node whose statement is defective")
    rev.add_argument("--statement", required=True, type=Path, help="the new Statement.lean")
    rev.add_argument("--request", required=True, type=Path, help="the revision request acted on")
    rev.add_argument(
        "--witness",
        type=Path,
        help="a Witness.lean for the revision, replacing the copied one (F08-R14)",
    )
    rev.add_argument(
        "--relation",
        choices=scaffold.RELATION_LABELS,
        help="scaffold the revision as a variant with this D-30 label (D-8 v3.46); without it "
        "the origin and relation are the old node's",
    )
    rev.add_argument(
        "--relation-proof",
        type=Path,
        help="the revision's Relation.lean, required by a label above related (D-30)",
    )

    con = sub.add_parser("consolidate", help="mark a duplicate node superseded (F08-R10; D-29)")
    common(con)
    con.add_argument("keep", help="the node that stays")
    con.add_argument("drop", help="the node that is superseded by it")
    con.add_argument("--no-toolchain", action="store_true", help="accept identical hashes only")
    con.add_argument("--out", type=Path, help="work directory (default: a fresh temp dir)")
    con.add_argument("--install", action="store_true", help="let elan install the pinned toolchain")
    con.add_argument("--sandbox", action="store_true", help="elaborate inside the step-3 image")
    con.add_argument("--image", help="sandbox image tag (default: built from gate/Dockerfile)")
    con.add_argument("--no-build", action="store_true", help="fail if the image is not present")

    st = sub.add_parser(
        "status", help="an abandonment, dispute or dormancy record (F08-R11; D-14, D-18, D-33)"
    )
    common(st)
    st.add_argument(
        "ref", help="a node id (abandoned, disputed) or the target id (dormant, active)"
    )
    st.add_argument("status", choices=[*curator.NODE_STATUSES, *curator.TARGET_STATUSES])
    st.add_argument("--cause", required=True, help="the published reasoning (D-33 b)")
    st.add_argument(
        "--reference",
        help="disputed only: the defect claim the curator accepts, as defects/<file> on the node "
        "(D-18 v3.28)",
    )
    st.add_argument(
        "--k", type=positive_int, default=curator.DEFAULT_K, help="D-33's K in force (at least 1)"
    )
    st.add_argument("--n", type=int, default=curator.DEFAULT_N_DAYS, help="D-33's N (days)")

    sh = sub.add_parser(
        "shelve",
        help="shelve a statement or retire one of its decompositions, or lift one, by an "
        "SSH-signed record (F31-R9; D-14 v3.47)",
    )
    common(sh)
    sh.add_argument("node_id", help="the node the record sits on")
    sh.add_argument("--cause", required=True, help="the published reasoning (D-14 v3.47)")
    sh.add_argument(
        "--route",
        help="retire one merged decomposition instead of the statement: the partial's file as "
        "graph.json's decompositions[].partial gives it (attempts/<file>.lean)",
    )
    sh.add_argument(
        "--unshelve", action="store_true", help="lift the shelving (or the retirement) instead"
    )
    sh.add_argument(
        "--key", required=True, type=Path, help="the signer's own SSH private key (ed25519)"
    )

    ml = sub.add_parser("missing-library", help="the D-13 aggregate for the curator (F08-R12)")
    ml.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    ml.add_argument("--target", help="target id (inferred when the graph has exactly one)")
    ml.add_argument("--threshold", type=int, default=curator.DEFAULT_THRESHOLD)

    led = sub.add_parser("ledger", help="the statement line for a merged proposal (F08-R13)")
    led.add_argument("--graph", required=True, type=Path)
    led.add_argument("--commit", required=True, help="the merge commit")

    stw = sub.add_parser(
        "stewards", help="a target's active stewards and the merge mention (F15-R12)"
    )
    stw.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    stw.add_argument("--target", required=True, help="the target the merge landed on")


def _add_cache_parsers(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """The olean cache (F10-R7, R8): ``cache fetch`` for a checkout, ``cache publish`` for the
    post-merge job."""
    top = sub.add_parser("cache", help="the olean cache a graph names in gate-spec.json (F10)")
    ops = top.add_subparsers(dest="cache_command", required=True)
    fetch = ops.add_parser("fetch", help="fetch the newest verified cache at or before a commit")
    fetch.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    fetch.add_argument("--target", help="target id (inferred when the graph has exactly one)")
    fetch.add_argument("--commit", default="HEAD", help="the graph commit to key on")
    fetch.add_argument("--out", type=Path, help="where to put it (default: a fresh temp dir)")
    pub = ops.add_parser("publish", help="build the merged tree's oleans, pack, upload (postmerge)")
    pub.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    pub.add_argument("--commit", default="HEAD", help="the merge commit the cache is keyed by")
    pub.add_argument("--target", help="target id (inferred when the graph has exactly one)")
    pub.add_argument("--bucket", help="the S3 bucket to upload to (omit: build and pack only)")
    pub.add_argument("--prefix", default="", help="key prefix inside the bucket")
    pub.add_argument("--out", type=Path, help="work directory (default: a fresh temp dir)")
    pub.add_argument("--install", action="store_true", help="let elan install the pinned toolchain")
    pub.add_argument("--sandbox", action="store_true", help="build inside the step-3 image")
    pub.add_argument("--image", help="sandbox image tag (default: from the spec, or built)")
    pub.add_argument("--no-build", action="store_true", help="fail if the image is not present")


def _add_import_build_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``import-build`` (D-38 v3.53; F35-R4, R5): the gate owner's job for one import."""
    ib = sub.add_parser(
        "import-build",
        help="build, replay and attest one imported development, and index its declarations",
    )
    ib.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    ib.add_argument("--target", required=True, help="the target that holds the import")
    ib.add_argument("--name", required=True, help="the import's name under imports/")
    ib.add_argument("--commit", default="HEAD", help="the graph commit the attestation names")
    ib.add_argument("--out", type=Path, help="work directory (default: a fresh temp dir)")
    ib.add_argument("--install", action="store_true", help="let elan install the pinned toolchain")
    ib.add_argument("--sandbox", action="store_true", help="build and judge inside the image")
    ib.add_argument("--image", help="sandbox image (default: the one the target's spec pins)")
    ib.add_argument("--no-build", action="store_true", help="fail if the image is not present")
    # R4: the job is not bound by the target's step3_caps; these are its own (§6).
    ib.add_argument("--wallclock-s", type=int, default=import_build.DEFAULT_WALLCLOCK_S)
    ib.add_argument("--memory-mib", type=int, default=import_build.DEFAULT_MEMORY_MIB)
    ib.add_argument("--cpu", type=float, default=import_build.DEFAULT_CPU)
    ib.add_argument(
        "--no-write", action="store_true", help="leave the checkout as it is; report only"
    )
    ib.add_argument("--bucket", help="the S3 bucket of the olean cache (omit: pack only)")
    ib.add_argument("--prefix", default="", help="key prefix inside the bucket")
    ib.add_argument(
        "--upload",
        type=Path,
        metavar="DIR",
        help="build nothing: upload the cache an earlier run packed under DIR (needs --bucket)",
    )


def _add_import_parser(acts: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """``intake import-fc`` (F11-R9; D-10): one registry statement, under its own licence."""
    imp = acts.add_parser("import-fc", help="import a Formal Conjectures statement (F11-R9)")
    imp.add_argument("source", type=Path, help="the statement file in a checkout of the registry")
    imp.add_argument("--at", dest="commit", required=True, help="the upstream commit, pinned")
    imp.add_argument("--graph", required=True, type=Path)
    imp.add_argument("--target", dest="target_id", required=True, help="the new target's id")
    imp.add_argument("--from", dest="record", required=True, type=Path, help="the curator's half")
    imp.add_argument("--witness", required=True, type=Path, help="the root's Witness.lean")
    imp.add_argument("--statement", type=Path, help="the statement adapted to D-3's shape")
    imp.add_argument("--defs", type=Path, help="ported definitions: the target's defs/ (F14-R12)")
    imp.add_argument(
        "--hazards",
        type=Path,
        help="the curator's step-6 acknowledgements for the root, a YAML list (F02-R4; F14-T18)",
    )
    imp.add_argument("--path", dest="rel_path", help="the file's path in the upstream repository")
    imp.add_argument("--repo", required=True, help="the upstream repository, e.g. owner/name")
    imp.add_argument("--url", required=True, help="where the file can be read upstream")
    imp.add_argument("--licence", required=True, help="the upstream SPDX identifier")
    imp.add_argument("--attribution", required=True, help="the attribution the licence requires")
    imp.add_argument("--upstream-author", required=True, help="who wrote the statement (D-10)")
    imp.add_argument("--spec", type=Path, help="gate-spec.json to inherit the gate's settings from")
    imp.add_argument("--author", required=True, help="the curator, on every record")
    imp.add_argument("--date", help="UTC timestamp of the act (default: now)")
    imp.add_argument("--branch", help="also commit what was written on this branch")
    imp.add_argument("--no-toolchain", action="store_true", help="skip admission (R2); testing")
    imp.add_argument("--out", type=Path, help="work directory (default: a fresh temp dir)")
    imp.add_argument("--install", action="store_true", help="let elan install the pin")
    imp.add_argument("--sandbox", action="store_true", help="admit inside the step-3 image")
    imp.add_argument("--image", help="sandbox image tag (default: built from gate/Dockerfile)")
    imp.add_argument("--no-build", action="store_true", help="fail if the image is not present")
    # F14-R4: the root's catalog evidence, written with the import.
    imp.add_argument("--evidence-from", type=Path, help="docs/lean_conjecture_catalog.json")
    imp.add_argument("--key", help="the catalog row for this statement, e.g. erdos:376")
    imp.add_argument("--network-commit", help="the network commit the catalog was read at")


def _add_import_proof_parsers(
    acts: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    """``intake import-proof`` and ``intake import-proof-file`` (F35-R7; D-6, D-38 v3.53)."""
    imp = acts.add_parser(
        "import-proof",
        help="take in a target whose proof exists in Lean elsewhere: the intake, and the plan",
    )
    imp.add_argument("target_id", help="the new target's id")
    imp.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    imp.add_argument("--from", dest="record", required=True, type=Path, help="the target.yaml")
    imp.add_argument("--statement", required=True, type=Path, help="the root's Statement.lean")
    imp.add_argument("--witness", required=True, type=Path, help="the root's Witness.lean")
    imp.add_argument("--root-id", help="the root node's id (default: the target's)")
    imp.add_argument("--defs", type=Path, help="the target's defs/ directory")
    imp.add_argument(
        "--hazards",
        type=Path,
        help="the curator's step-6 acknowledgements for the root, a YAML list (F02-R4)",
    )
    imp.add_argument(
        "--import",
        dest="imports",
        action="append",
        required=True,
        type=Path,
        metavar="DIR",
        help="where an import is staged: the directory, named for the import, that holds its "
        "import.yaml and src/ (repeatable). It is read and checked, never copied: the import "
        "is a pull request of its own",
    )
    imp.add_argument(
        "--node",
        dest="nodes",
        action="append",
        type=Path,
        metavar="DIR",
        help="a further node: a directory named for its id holding Statement.lean, "
        "Witness.lean, and Relation.lean with its `-- relation:` line (or a one-word "
        "`relation` file; neither: related), optionally hazards.yaml (repeatable)",
    )
    imp.add_argument(
        "--memory-mib",
        type=int,
        help="the target's step3_caps.memory_mib (default: the inherited spec's; F35-Q10)",
    )
    imp.add_argument(
        "--staging",
        type=Path,
        help="where the further nodes are staged for their own pull requests (default: "
        ".opn-import-proof-<target> beside the checkout)",
    )
    imp.add_argument(
        "--spec",
        type=Path,
        help="gate-spec.json to take the gate's own settings from (default: the graph's)",
    )
    imp.add_argument("--author", required=True, help="the curator, on every record")
    imp.add_argument("--date", help="UTC timestamp of the act (default: now)")
    imp.add_argument("--branch", help="also commit what was written on this branch")
    imp.add_argument("--arxiv", action="append", metavar="CODE", help="as `intake new`")
    imp.add_argument("--msc", action="append", metavar="CODE", help="as `intake new`")
    imp.add_argument("--no-toolchain", action="store_true", help="skip admission (R2); testing")
    imp.add_argument("--out", type=Path, help="work directory (default: a fresh temp dir)")
    imp.add_argument("--install", action="store_true", help="let elan install the pin")
    imp.add_argument("--sandbox", action="store_true", help="admit inside the step-3 image")
    imp.add_argument("--image", help="sandbox image tag (default: built from gate/Dockerfile)")
    imp.add_argument("--no-build", action="store_true", help="fail if the image is not present")

    pf = acts.add_parser(
        "import-proof-file",
        help="write a node's Proof.lean naming a theorem of an import its META lists",
    )
    pf.add_argument("target_id")
    pf.add_argument("--graph", required=True, type=Path)
    pf.add_argument("--node", required=True, help="the node the proof is of")
    pf.add_argument(
        "--theorem",
        required=True,
        help="the import's theorem the proof names: an entry theorem, unless --term is given",
    )
    pf.add_argument(
        "--term",
        help="the proof term, where the bare theorem name does not prove the statement "
        "(an application, a lambda); its constants are the gate's to check",
    )
    pf.add_argument(
        "--module",
        action="append",
        metavar="MODULE",
        help="a module of the import to import (repeatable; default: the one that declares "
        "--theorem, from the import build's declarations.json)",
    )
    pf.add_argument("--branch", help="also commit what was written on this branch")


def _add_intake_parsers(  # noqa: PLR0915 — one statement per flag
    sub: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    """Curated intake and the fidelity ladder (F11-R2, R3, R5; D-6, D-9, D-10)."""
    intk = sub.add_parser("intake", help="curated target intake (F11-R2, R5; D-6)")
    acts = intk.add_subparsers(dest="action", required=True)

    new_t = acts.add_parser("new", help="take a target in: record, spec, root, defs, certificates")
    new_t.add_argument("target_id", help="the new target's id")
    new_t.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    new_t.add_argument("--from", dest="record", required=True, type=Path, help="the target.yaml")
    new_t.add_argument("--root", required=True, type=Path, help="the root node directory")
    new_t.add_argument("--defs", type=Path, help="the target's defs/ directory")
    new_t.add_argument(
        "--spec",
        type=Path,
        help="gate-spec.json to take the gate's own settings from (default: the graph's, when "
        "every existing target agrees on one)",
    )
    new_t.add_argument("--author", required=True, help="the curator, on every record")
    new_t.add_argument("--date", help="UTC timestamp of the act (default: now)")
    new_t.add_argument("--branch", help="also commit what was written on this branch")
    new_t.add_argument(
        "--arxiv",
        action="append",
        metavar="CODE",
        help="an arXiv category the mathematics belongs to, e.g. math.NT (one or two; with "
        "--msc, writes the record's classification, F25-R4)",
    )
    new_t.add_argument(
        "--msc",
        action="append",
        metavar="CODE",
        help="an MSC 2020 code, e.g. 11A41 (one to eight; with --arxiv)",
    )
    new_t.add_argument("--no-toolchain", action="store_true", help="skip admission (R2); testing")
    new_t.add_argument("--out", type=Path, help="work directory (default: a fresh temp dir)")
    new_t.add_argument("--install", action="store_true", help="let elan install the pin")
    new_t.add_argument("--sandbox", action="store_true", help="admit inside the step-3 image")
    new_t.add_argument("--image", help="sandbox image tag (default: built from gate/Dockerfile)")
    new_t.add_argument("--no-build", action="store_true", help="fail if the image is not present")

    post = acts.add_parser("post", help="record the D-10 posting (F11-R5)")
    post.add_argument("target_id")
    post.add_argument("--graph", required=True, type=Path)
    post.add_argument("--venue", required=True, help="where it was posted")
    post.add_argument("--url", required=True, help="the posting's url")
    post.add_argument("--date", help="UTC timestamp of the posting (default: now)")
    post.add_argument("--branch", help="also commit what was written on this branch")

    _add_import_parser(acts)
    _add_import_proof_parsers(acts)

    act = acts.add_parser("activate", help="flip the target to active, or say what is missing")
    act.add_argument("target_id")
    act.add_argument("--graph", required=True, type=Path)
    act.add_argument("--author", required=True, help="the curator, on the record")
    act.add_argument("--date", help="UTC timestamp of the act (default: now)")
    act.add_argument("--branch", help="also commit what was written on this branch")

    fid = sub.add_parser("fidelity", help="attest a statement's fidelity (F11-R3; D-9 v3.12)")
    fid.add_argument("target_id")
    fid.add_argument("subject", help="`root`, or the name of one definition in defs/")
    fid.add_argument("grade", choices=list(fidelity.GRADES))
    fid.add_argument("--graph", required=True, type=Path)
    fid.add_argument("--by", required=True, dest="by", help="the attestor (not the author, D-9)")
    fid.add_argument("--evidence", required=True, type=Path, help="a file holding what was checked")
    fid.add_argument("--subject-author", help="required only for a subject with no certificate yet")
    fid.add_argument("--date", help="UTC timestamp of the act (default: now)")
    fid.add_argument("--branch", help="also commit what was written on this branch")
    # F12-R9, R15: a signature needs the QA pass complete, and every exhibit it rests on is
    # replayed through the toolchain first — sandboxed like the screens when asked (C9).
    fid.add_argument("--out", type=Path, help="work directory for the replay (default: temp)")
    fid.add_argument("--install", action="store_true", help="let elan install the pinned toolchain")
    fid.add_argument("--sandbox", action="store_true", help="replay inside the step-3 image")
    fid.add_argument("--image", help="sandbox image tag (default: from the spec)")
    fid.add_argument("--no-build", action="store_true", help="fail if the image is not present")

    _add_steward_parsers(sub)
    _add_review_parsers(sub)
    _add_source_parsers(sub)

    ev = sub.add_parser("evidence", help="record a root's catalog evidence (F14-R3, R4)")
    ev_acts = ev.add_subparsers(dest="action", required=True)
    ev_add = ev_acts.add_parser("add", help="write the evidence record and the attempts it names")
    ev_add.add_argument("target_id")
    ev_add.add_argument("--graph", required=True, type=Path)
    ev_add.add_argument("--catalog", required=True, type=Path, help="lean_conjecture_catalog.json")
    ev_add.add_argument("--key", required=True, help="the catalog row, e.g. erdos:376")
    ev_add.add_argument("--network-commit", required=True, help="the commit the catalog is read at")
    ev_add.add_argument("--author", required=True, help="the curator recording it")
    ev_add.add_argument("--date", help="UTC timestamp of the act (default: now)")
    ev_add.add_argument("--branch", help="also commit what was written on this branch")


def _add_source_parsers(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """F35-R14 (D-37 v3.53): stage a paper's source text for a curator's pull request."""
    top = sub.add_parser("source", help="a paper's source text held beside a target (F35-R11)")
    acts = top.add_subparsers(dest="action", required=True)
    fetch = acts.add_parser(
        "fetch-arxiv",
        help="download one version's e-print source and stage sources/<sha256>/ (F35-R14)",
    )
    fetch.add_argument("identifier", help="the arXiv identifier with its version: 2505.00727v2")
    fetch.add_argument("--graph", required=True, type=Path)
    fetch.add_argument("--target", required=True, help="the target the source is held under")
    fetch.add_argument("--curator", required=True, help="the curator's login, for the record")
    fetch.add_argument(
        "--licence",
        help="the licence the text is under, stated by the curator; default: the listing's own",
    )
    fetch.add_argument(
        "--permission",
        type=Path,
        help="a YAML file holding the rights holder's grant (grantor, date, licence, scope, kept)",
    )
    fetch.add_argument("--main", help="the top-level .tex file, when the archive does not say")
    fetch.add_argument("--title", help="the paper's title; default: the listing's")
    fetch.add_argument(
        "--author", action="append", help="an author, repeatable; default: the listing's"
    )
    fetch.add_argument("--date", help="UTC timestamp of the act (default: now)")


SECTIONS_HELP = (
    "approve only these sections, comma-separated keys as glosses.json lists them (whole; "
    "overview, steps:s1,s2 ...): writes a v2 signature; omitted, a v1 signature approving every "
    "section (F21-R13)"
)


def _section_keys(raw: str) -> list[str]:
    """``--sections``: section keys, comma-separated. A ``steps:`` key holds commas of its own
    (``steps:s1,s2``), so a part that is not a key of its own continues the ``steps:`` key
    before it."""
    keys: list[str] = []
    for part in (p.strip() for p in raw.split(",")):
        if not part:
            continue
        if keys and keys[-1].startswith(sections.STEPS) and not _starts_a_key(part):
            keys[-1] = f"{keys[-1]},{part}"
        else:
            keys.append(part)
    if not keys:
        msg = "--sections names at least one section key"
        raise argparse.ArgumentTypeError(msg)
    return keys


def _starts_a_key(part: str) -> bool:
    return part in (sections.OVERVIEW, sections.WHOLE) or part.startswith(sections.STEPS)


def _add_gloss_parsers(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """The steward's commands on glosses and explainers (F20-R12)."""
    gl = sub.add_parser("gloss", help="revise, file and sign glosses and explainers (F20-R12)")
    gl_acts = gl.add_subparsers(dest="action", required=True)
    grev = gl_acts.add_parser(
        "revise", help="write the current version of a gloss or explainer to an editable file"
    )
    grev.add_argument("target_id")
    grev.add_argument(
        "subject",
        help="statement:<node>, witness:<node>, relation:<node>, definition:<module under defs/>, "
        "or explainer:<node>[:<proof hash>] (default: the node's Proof.lean)",
    )
    grev.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    grev.add_argument("--by", required=True, help="the author of the new version")
    grev.add_argument("--out", type=Path, help="where to write it (default: ./<subject>.md)")
    grev.add_argument("--chain", help="a version hash naming the chain to revise, when several")
    grev.add_argument("--licence", default="CC-BY-4.0", help="the licence of a new chain")
    grev.add_argument("--date", help="UTC timestamp of the act (default: now)")
    gfile = gl_acts.add_parser(
        "file", help="check an edited gloss or explainer, name it by its hash and place it"
    )
    gfile.add_argument("path", type=Path)
    gfile.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    gfile.add_argument(
        "--author",
        help="the login that will open the pull request (default: OPN_PR_AUTHOR); anyone may "
        "supersede a signed version, and a change to verified words is pending (F21-R13)",
    )
    gfile.add_argument("--branch", help="also commit what was written on this branch")
    gsign = gl_acts.add_parser(
        "sign", help="I have read this against the Lean it names, and it says what the Lean says"
    )
    gsign.add_argument("target_id")
    gsign.add_argument("gloss", help="the gloss's hash, its file name under gloss/")
    gsign.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    gsign.add_argument("--by", required=True, dest="by", help="the signer's GitHub login")
    gsign.add_argument("--key", required=True, type=Path, help="the signer's own SSH private key")
    gsign.add_argument("--date", help="UTC timestamp of the act (default: now)")
    gsign.add_argument("--branch", help="also commit what was written on this branch")
    gsign.add_argument("--sections", type=_section_keys, help=SECTIONS_HELP)
    gcov = gl_acts.add_parser(
        "coverage", help="every Lean file and proof artifact, with its words or why none (R20)"
    )
    gcov.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")


def _add_review_parsers(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """The curator's commands on a target's formalization review (F26; D-9 v3.39)."""
    top = sub.add_parser("review", help="a target's formalization review (F26; D-9 v3.39)")
    acts = top.add_subparsers(dest="action", required=True)
    op = acts.add_parser(
        "open",
        help="open the background review of a target that has none — review.yaml opened by the "
        "network and the root's statement as the first candidate — into the checkout, for a "
        "curator's direct commit (F26-R2); a target with a review is left alone",
    )
    op.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    which = op.add_mutually_exclusive_group(required=True)
    which.add_argument("--target", help="one target id")
    which.add_argument(
        "--all", action="store_true", help="every target with a gate-spec.json, one line each"
    )
    op.add_argument("--date", help="the day of the opening, YYYY-MM-DD (default: today, UTC)")
    rn = acts.add_parser(
        "run",
        help="run the review's automated stages 3, 4 and 6 (F26-R13): exhibits, intent tests, "
        "questions and pair records written under targets/<id>/review/ in the checkout, nothing "
        "committed; idempotent",
    )
    rn.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    rn.add_argument("--target", required=True, help="the target whose review runs")
    rn.add_argument("--run", default="local", help="the run id the exhibits name (default: local)")
    rn.add_argument("--date", help="the day the records carry, YYYY-MM-DD (default: today, UTC)")
    rn.add_argument("--jobs", type=int, default=4, help="elaborations at a time (default: 4)")
    rn.add_argument(
        "--sandbox", action="store_true", help="elaborate every check inside the step-3 image"
    )
    rn.add_argument("--image", help="sandbox image tag (default: from the spec)")
    rn.add_argument("--no-build", action="store_true", help="fail if the image is missing")


def _add_steward_parsers(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """The steward's two acts and the curator's check (F15-R2; D-32 v3.17)."""
    top = sub.add_parser("steward", help="a steward's signed commitment or step-down (F15-R1)")
    acts = top.add_subparsers(dest="action", required=True)

    def act(name: str, help_text: str, *, identity: bool) -> argparse.ArgumentParser:
        p = acts.add_parser(name, help=help_text)
        p.add_argument("target_id", help="the target the record is for")
        p.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
        p.add_argument("--login", required=True, help="the steward's GitHub login")
        if identity:
            p.add_argument("--name", required=True, help="the steward's display name")
            p.add_argument(
                "--link", required=True, help="one identity link: an institutional page or ORCID"
            )
        p.add_argument(
            "--key", required=True, type=Path, help="the steward's own SSH private key (ed25519)"
        )
        p.add_argument("--date", help="UTC timestamp of the act (default: now)")
        p.add_argument("--branch", help="also commit what was written on this branch")
        return p

    act("commit", "sign the commitment to digest and write up the target", identity=True)
    act("step-down", "sign a step-down; the target refuses claims with no steward", identity=False)

    chk = acts.add_parser(
        "check", help="for a curator: does the record verify, is the key the login's?"
    )
    chk.add_argument("record", type=Path, help="the stewards/<n>.yaml file")
    chk.add_argument(
        "--keys-from",
        type=Path,
        help="a file holding the login's published keys (default: fetch github.com/<login>.keys)",
    )
    chk.add_argument("--offline", action="store_true", help="verify the signature only; no fetch")

    exp = sub.add_parser("explainer", help="sign an explainer as a comprehension claim (F15-R8)")
    exp_acts = exp.add_subparsers(dest="action", required=True)
    esign = exp_acts.add_parser(
        "sign", help="I can explain this proof without the tool that produced it"
    )
    esign.add_argument("target_id")
    esign.add_argument("node_id")
    esign.add_argument("explainer", help="the explainer's hash, its file name under explainer/")
    esign.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    esign.add_argument("--by", required=True, dest="by", help="the signer's GitHub login")
    esign.add_argument("--key", required=True, type=Path, help="the signer's own SSH private key")
    esign.add_argument("--date", help="UTC timestamp of the act (default: now)")
    esign.add_argument("--branch", help="also commit what was written on this branch")
    esign.add_argument("--sections", type=_section_keys, help=SECTIONS_HELP)

    wu = sub.add_parser("writeup", help="record a paper or a note about a target (F15-R6; D-32)")
    wu_acts = wu.add_subparsers(dest="action", required=True)
    wrec = wu_acts.add_parser("record", help="sign that a paper or note exists, and where")
    wrec.add_argument("target_id")
    wrec.add_argument("--graph", required=True, type=Path, help="path to the graph checkout")
    wrec.add_argument("--kind", required=True, choices=list(writeup.KINDS))
    wrec.add_argument("--title", required=True)
    wrec.add_argument("--url", required=True, help="where the write-up is published (https)")
    wrec.add_argument("--by", required=True, dest="by", help="the signer's GitHub login")
    wrec.add_argument("--key", required=True, type=Path, help="the signer's own SSH private key")
    wrec.add_argument("--date", help="UTC timestamp of the act (default: now)")
    wrec.add_argument("--branch", help="also commit what was written on this branch")


def _add_qa_parsers(  # noqa: PLR0915 — one statement per flag
    sub: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    """F12: the statement-QA pass, one command per layer of D-9 v3.12's pass."""
    top = sub.add_parser("qa", help="the statement-QA pass over a subject (F12; D-9 v3.12)")
    acts = top.add_subparsers(dest="action", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("target_id")
        p.add_argument("subject", help="`root`, or the name of one definition in defs/")
        p.add_argument("--graph", required=True, type=Path)
        p.add_argument("--date", help="UTC timestamp of the run (default: now)")
        p.add_argument("--branch", help="also commit what was written on this branch")

    scr = acts.add_parser("screen", help="the soundness screens on the root statement (F12-R3)")
    common(scr)
    scr.add_argument("--out", type=Path, help="work directory (default: a fresh temp dir)")
    scr.add_argument("--install", action="store_true", help="let elan install the pinned toolchain")
    scr.add_argument(
        "--sandbox",
        action="store_true",
        help="elaborate inside the step-3 image, as the authoritative run must (F12 §7, C9)",
    )
    scr.add_argument("--image", help="sandbox image tag (default: from the spec)")
    scr.add_argument("--no-build", action="store_true", help="fail if the image is not present")
    scr.add_argument(
        "--by", default=qa.SCREEN_CONTRIBUTOR, help="the contributor a finding's claim names"
    )

    brf = acts.add_parser("brief", help="the grounded review brief (F12-R6): a judgement")
    common(brf)
    brf.add_argument("--out", type=Path, help="work directory (default: a fresh temp dir)")
    brf.add_argument("--install", action="store_true", help="let elan install the pinned toolchain")
    brf.add_argument("--sandbox", action="store_true", help="elaborate inside the step-3 image")
    brf.add_argument("--image", help="sandbox image tag (default: from the spec)")
    brf.add_argument("--no-build", action="store_true", help="fail if the image is not present")

    bt = acts.add_parser("backtranslate", help="English from the Lean alone (F12-R7)")
    common(bt)

    eq = acts.add_parser(
        "equivalence", help="both implications between the root and a node or formalization (R8)"
    )
    common(eq)
    eq.add_argument("other", help="the node or formalization stating the conjecture independently")
    eq.add_argument(
        "--formalization",
        action="store_true",
        help="`other` names a formalization under formalizations/, never a node (F14-R8)",
    )
    eq.add_argument("--out", type=Path, help="work directory (default: a fresh temp dir)")
    eq.add_argument("--install", action="store_true", help="let elan install the pinned toolchain")
    eq.add_argument("--sandbox", action="store_true", help="elaborate inside the step-3 image")
    eq.add_argument("--image", help="sandbox image tag (default: from the spec)")
    eq.add_argument("--no-build", action="store_true", help="fail if the image is not present")

    att = acts.add_parser("attempt", help="record a documented external attempt (F12-R10)")
    att.add_argument("target_id")
    att.add_argument("--graph", required=True, type=Path)
    att.add_argument("--venue", required=True, help="where it is documented")
    att.add_argument("--system", required=True, help="the prover system or person")
    att.add_argument("--url", required=True)
    att.add_argument(
        "--on", dest="attempt_date", required=True, help="the attempt's day, YYYY-MM-DD"
    )
    att.add_argument(
        "--statement-hash",
        help="the root hash the attempt ran against (default: the current one); an attempt on "
        "an earlier revision counts for nothing, which is the guard",
    )
    att.add_argument("--note")
    att.add_argument("--date", help="UTC timestamp of the act (default: now)")
    att.add_argument("--branch", help="also commit what was written on this branch")

    rel = acts.add_parser("relevance", help="sign why a related variant is pertinent (F12-R13)")
    rel.add_argument("target_id")
    rel.add_argument("variant", help="the related variant's node id")
    rel.add_argument("--graph", required=True, type=Path)
    rel.add_argument("--by", required=True, dest="by", help="the signer (not the proposer)")
    rel.add_argument("--text", required=True, help="why it bears on the target, in one sentence")
    rel.add_argument("--date", help="UTC timestamp of the act (default: now)")
    rel.add_argument("--branch", help="also commit what was written on this branch")

    rte = acts.add_parser("route", help="route a positive screen's claim (F12-R4; D-9 v3.12)")
    common(rte)
    rte.add_argument("claim", help="the file name of the screen-finding claim under defects/")
    rte.add_argument("--reading", required=True, choices=list(qa.READINGS))
    rte.add_argument(
        "--class",
        dest="defect_class",
        required=True,
        help="the D-16 class for a misformalization, or the class that best fits the exhibit",
    )
    rte.add_argument("--by", required=True, dest="by", help="the curator routing it")
    rte.add_argument("--note", help="why, in a sentence")

    # F12-T8 (finding D3): the pull request's check on a QA record, not a curator act — so a
    # command of its own beside ``exhibits``, not a ``qa`` action.
    rr = sub.add_parser(
        "qa-rerun", help="re-run the passes a pull request's QA record claims (F12-T8)"
    )
    rr.add_argument("--graph", required=True, type=Path)
    rr.add_argument("--base", required=True)
    rr.add_argument("--head", default="HEAD")
    rr.add_argument("--date", help="UTC timestamp for the re-run's rows (default: now)")
    rr.add_argument("--out", type=Path, help="work directory (default: a fresh temp dir)")
    rr.add_argument("--install", action="store_true", help="let elan install the pinned toolchain")
    rr.add_argument(
        "--sandbox",
        action="store_true",
        help="re-run inside the step-3 image, as the authoritative gate must (C9)",
    )
    rr.add_argument("--image", help="sandbox image tag (default: from the spec)")
    rr.add_argument("--no-build", action="store_true", help="fail if the image is not present")


def _add_sandbox_args(p: argparse.ArgumentParser) -> None:
    """The flags every sandboxed run shares (reproduce, gate, postmerge)."""
    p.add_argument("--out", type=Path, help="output directory (default: a fresh temp dir)")
    p.add_argument("--image", help="sandbox image tag (default: built from gate/Dockerfile)")
    p.add_argument("--no-build", action="store_true", help="fail if the image is not present")


def main(argv: Sequence[str] | None = None) -> int:
    """Every command, behind the one boundary where the gate's errors become exit codes: a
    ``CliError`` or any input/environment error is exit 2 on stderr; a curator command's refusal
    is ``{"ok": false, "refused": ...}`` and exit 1 (conventions §5)."""
    args = build_parser().parse_args(argv)
    try:
        settings = config.load()
    except config.ConfigError as exc:
        return _usage_error(exc)
    logging.basicConfig(level=settings.log_level, format="%(levelname)s %(name)s: %(message)s")
    commands = {
        "pregate": run_pregate,
        "reproduce": run_reproduce,
        "footprints": run_footprints,
        "lemmas-backfill": run_lemmas_backfill,
        "export-palomar": run_export_palomar,
        "palomar-port": run_palomar_port,
        "palomar-feed": run_palomar_feed,
        "outline": run_outline,
        "close": run_close,
        "gate": run_gate,
        "classify": run_classify,
        "exhibits": run_exhibits,
        "pair-proofs": run_pair_proofs,
        "qa-rerun": run_qa_rerun,
        "revise": run_revise,
        "consolidate": run_consolidate,
        "status": run_status,
        "shelve": run_shelve,
        "missing-library": run_missing_library,
        "ledger": run_ledger,
        "stewards": run_stewards,
        "intake": run_intake,
        "qa": run_qa,
        "fidelity": run_fidelity,
        "evidence": run_evidence,
        "source": run_source,
        "steward": run_steward,
        "explainer": run_explainer,
        "gloss": run_gloss,
        "review": run_review,
        "writeup": run_writeup,
        "postmerge": run_postmerge,
        "admit": run_admit,
        "hazards": run_hazards,
        "products": run_products,
        "sign": run_sign,
        "cache": run_cache,
        "import-build": run_import_build,
    }
    try:
        return commands[args.command](args, settings)
    except CliError as exc:
        return _usage_error(exc)
    except curator.CuratorError as exc:  # a refusal, with the reason: nothing was written
        return _refused(exc)
    except _REFUSALS as exc:
        return _refused(exc) if args.command in CURATOR_COMMANDS else _usage_error(exc)
    except _ENVIRONMENT_ERRORS as exc:
        return _usage_error(exc)


def _usage_error(exc: Exception) -> int:
    sys.stderr.write(f"opn-gate: {exc}\n")
    return EXIT_ERROR


def _refused(exc: Exception) -> int:
    sys.stdout.write(json.dumps({"ok": False, "refused": str(exc)}, indent=2) + "\n")
    sys.stderr.write(f"opn-gate: refused: {exc}\n")
    return EXIT_FAIL


def _read_flag_file(path: Path, flag: str) -> str:
    """The text a flag names — read before any expensive work, so a wrong path is a usage
    error and not a traceback after the export, the image build and the run (F08-Q18)."""
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        msg = f"cannot read {flag} {path}: {exc.strerror or exc}"
        raise CliError(msg) from exc


# --- pregate ------------------------------------------------------------------------------------


def run_pregate(args: argparse.Namespace, settings: config.Settings) -> int:
    graph: Path = args.graph.resolve()
    if not graph.is_dir():
        msg = f"graph checkout not found: {graph}"
        raise CliError(msg)
    target_id = args.target or infer_target(graph)
    claim = Claim(target_id, args.node)
    spec_path = layout.gate_spec_path(graph, target_id)
    try:
        spec = schemas.load_json(spec_path, "gate-spec/v1")
    except schemas.SchemaError as exc:
        msg = f"cannot load {spec_path}: {exc}"
        raise CliError(msg) from exc
    try:
        tc = toolchain.LocalToolchain.from_settings(settings)
    except toolchain.ToolchainMissingError as exc:
        raise CliError(str(exc)) from exc
    if args.sign is not None and not args.sign.is_file():
        msg = f"--sign {args.sign} is not a file"
        raise CliError(msg)

    changes: list[Change] | None = None if args.no_diff else worktree_changes(graph, args.base)
    out_dir: Path = (args.out or Path(tempfile.mkdtemp(prefix="opn-pregate-"))).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    ctx = RunContext(
        graph_root=graph,
        claim=claim,
        spec=spec,
        gate_spec_hash=schemas.content_hash(spec_path.read_bytes()),
        changes=changes,
        workdir=out_dir / "work",
        toolchain=tc,
        settings=settings,
        install_toolchain=bool(args.install),
    )
    fetched = attach_cache(ctx, graph, head_commit(graph), out_dir)
    verdict = pipeline.run_submission(ctx)
    doc = attestation.build(
        ctx,
        verdict,
        graph_commit=None if args.no_diff else clean_head(graph),
        tooling={"model": args.model, "harness": args.harness},
    )
    if args.sign is not None:
        try:
            sig = signer.SshKeygenSigner().sign(
                attestation.signed_bytes(doc), args.sign, "contributor"
            )
        except signer.SignerError as exc:
            msg = f"cannot sign with {args.sign}: {exc}"
            raise CliError(msg) from exc
        doc["signature"] = {
            "kind": sig.kind,
            "key_id": sig.key_id,
            "value": sig.value,
            "timestamp": doc["signature"]["timestamp"],
        }
        schemas.validate(doc, attestation.SCHEMA)
    return emit(verdict, doc, out_dir, settings, olean_cache=cache_report(ctx, fetched))


def head_commit(graph: Path) -> str | None:
    """HEAD's sha whether or not the tree is dirty (the cache is keyed by ancestry, F10-R7);
    ``None`` for a bare tree."""
    if _git(graph, "rev-parse", "--is-inside-work-tree").returncode != 0:
        return None
    head = _git(graph, "rev-parse", "HEAD")
    return head.stdout.strip() if head.returncode == 0 and head.stdout.strip() else None


def attach_cache(
    ctx: RunContext, git_root: Path, commit: str | None, out_dir: Path
) -> cache.FetchResult:
    """F10-R7: fetch the newest olean cache at or before ``commit`` into the run's directory and
    hand it to the build step; a miss, a corrupt archive or an unreachable store means the run
    builds everything itself (C7) and says so in the summary."""
    result = cache.prepare(ctx.spec, git_root, commit, out_dir / "olean-cache")
    ctx.data["olean_cache_usage"] = cache.Usage(commit=result.commit)
    if result.fetched is not None:
        ctx.data["olean_cache"] = result.fetched
    return result


def cache_report(ctx: RunContext, fetched: cache.FetchResult) -> dict[str, Any]:
    usage: cache.Usage | None = ctx.data.get("olean_cache_usage")
    report = fetched.as_dict()
    report.update(usage.as_dict() if usage is not None else {"hits": [], "misses": []})
    return report


#: F07-R13, T14: what a submission declares rather than what the tree proves. A reproduction
#: copies them from the committed record, as it copies step 9, because none is a function of
#: the checked tree (D-5).
DECLARED_FIELDS: tuple[str, ...] = (
    "submitter",
    "model_and_tooling",
    "tooling",
    "precheck_attestation",
    # D-23 v3.37 (F25-R3): the structured disclosure, declared like the string beside it; a
    # hole's record carries the partial's (F32-R5), so either record needs it copied (F32-T7).
    "automation",
)


def with_declared(reproduction: dict[str, Any], committed: dict[str, Any]) -> dict[str, Any]:
    """The reproduction with the committed record's declared fields (D-5, F07-T14)."""
    out = dict(reproduction)
    for key in DECLARED_FIELDS:
        if key in committed:
            out[key] = committed[key]
    return out


def declare_submitter(doc: dict[str, Any], login: str | None) -> dict[str, Any]:
    """R13's second clause: with no pseudonym in a submission block, the record names the
    login that opened the pull request (``--author`` or ``OPN_PR_AUTHOR``), never nobody."""
    if doc.get("submitter") is None and login:
        doc = {**doc, "submitter": login}
        schemas.validate(doc, attestation.SCHEMA)
    return doc


def emit(
    verdict: pipeline.Verdict,
    doc: dict[str, Any],
    out_dir: Path,
    settings: config.Settings,
    *,
    olean_cache: dict[str, Any] | None = None,
) -> int:
    """Write the verdict and the attestation, print the summary. The cache report rides in the
    summary and ``cache.json`` only: the attestation is a function of the tree and the pinned
    tooling alone (D-5), and whether a dependency's olean was compiled or fetched is not."""
    verdict_doc = verdict.as_dict(settings.diagnostic_max_bytes)
    (out_dir / "verdict.json").write_bytes(schemas.canonical_json(verdict_doc))
    (out_dir / "attestation.json").write_bytes(schemas.canonical_json(doc))
    summary = dict(verdict_doc)
    summary["attestation"] = str(out_dir / "attestation.json")
    summary["verdict_file"] = str(out_dir / "verdict.json")
    if olean_cache is not None:
        (out_dir / "cache.json").write_bytes(schemas.canonical_json(olean_cache))
        summary["olean_cache"] = olean_cache
    sys.stdout.write(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    if verdict.verdict == "pass":
        return EXIT_PASS
    if verdict.verdict == "bounced":
        return EXIT_BOUNCED
    return EXIT_FAIL


# --- reproduce ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class RunningNetwork:
    """The network checkout this process runs from (F07-T65): its ``HEAD``, ``None`` when it is
    not a git checkout, and the paths under ``gate/`` that differ from that commit."""

    commit: str | None
    dirty: tuple[str, ...] = ()


def running_network_commit() -> RunningNetwork:
    """``git rev-parse HEAD`` and ``git status --porcelain -- gate`` on the repository this
    module was loaded from: the gate that is actually running, whatever a spec says it should be."""
    root = GATE_DIR.parent
    head = _git(root, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    if head.returncode != 0 or not head.stdout.strip():
        return RunningNetwork(None)
    status = _git(root, "status", "--porcelain", "--", "gate")
    dirty = tuple(line[3:] for line in status.stdout.splitlines() if line.strip())
    return RunningNetwork(head.stdout.strip(), dirty)


def pinned_network_commit(graph: Path, commit: str, target: str | None) -> str | None:
    """The ``network_commit`` of the target's ``gate-spec.json`` at ``commit``, read from git
    before any tree is exported; ``None`` when it cannot be read (the run then fails where it
    always has, loading the spec)."""
    if target is None:
        listing = _git(graph, "ls-tree", "--name-only", "-d", f"{commit}:targets")
        targets = listing.stdout.split() if listing.returncode == 0 else []
        if len(targets) != 1:
            return None
        target = targets[0]
    shown = _git(graph, "show", f"{commit}:targets/{target}/gate-spec.json")
    if shown.returncode != 0:
        return None
    try:
        pin = json.loads(shown.stdout).get("network_commit")
    except (ValueError, AttributeError):
        return None
    return pin if isinstance(pin, str) else None


def network_mismatch(
    pinned: str | None, running: RunningNetwork, *, check_dirty: bool = True
) -> Diagnostic | None:
    """``network-mismatch`` when the running gate is not the one ``pinned`` names: another
    commit, no git checkout at all, or (with ``check_dirty``) edits under ``gate/``. A pin that
    could not be read is not judged here; loading the spec refuses it as it always has."""
    if pinned is None:
        return None
    dirty = list(running.dirty) if check_dirty else []
    if running.commit == pinned and not dirty:
        return None
    if running.commit is None:
        why = "the gate is not running from a git checkout of the network repository"
    elif running.commit != pinned:
        why = f"the gate is running from network commit {running.commit}"
    else:
        why = f"the gate's own files differ from {pinned}: {', '.join(dirty)}"
    return Diagnostic(
        "network-mismatch",
        f"the spec pins network commit {pinned}, but {why}; check the network repository out "
        "at the pin (D-5: a record speaks for the pinned gate only)",
        {"pinned": pinned, "running": running.commit, "dirty": dirty},
    )


def refuse_network_mismatch(mismatch: Diagnostic) -> int:
    """Refuse before any tree is exported or image built: a gate other than the pinned one
    cannot speak for the pin (D-5, F07-T65). Exit 2, an environment error, with the diagnostic."""
    sys.stdout.write(json.dumps({"verdict": "refused", "diagnostic": mismatch.as_dict()}) + "\n")
    sys.stderr.write(f"opn-gate: {mismatch.message}\n")
    return EXIT_ERROR


def run_reproduce(args: argparse.Namespace, settings: config.Settings) -> int:
    graph, commit = _checkout_and_commit(args.graph, args.commit)
    mismatch = network_mismatch(
        pinned_network_commit(graph, commit, args.target), running_network_commit()
    )
    if mismatch is not None:
        if not args.allow_network_mismatch:
            return refuse_network_mismatch(mismatch)
        sys.stderr.write(f"opn-gate: --allow-network-mismatch: {mismatch.message}\n")
    committed: dict[str, Any] | None = None
    if args.compare is not None:  # read before the run, so a wrong path costs no sandbox
        try:
            committed = schemas.load_json(args.compare)
        except schemas.SchemaError as exc:
            msg = f"cannot load --compare {args.compare}: {exc}"
            raise CliError(msg) from exc
    out_dir = _out_dir(args.out, "opn-reproduce-")
    # F32-R6: a hole born proved is reproduced by replaying the partial that carried its proof.
    parent = born_proved_parent(graph, commit, args.target, args.node)
    ctx = _sandboxed_context(
        graph,
        commit,
        out_dir,
        target=args.target,
        node=parent or args.node,
        settings=settings,
        image=args.image,
        no_build=args.no_build,
    )
    verdict = pipeline.run_submission(ctx)
    doc = attestation.build(ctx, verdict, graph_commit=commit)
    code = emit(verdict, doc, out_dir, settings)
    if parent is not None:
        path = reproduce_hole(ctx, verdict, doc, hole=args.node, out_dir=out_dir, commit=commit)
        sys.stdout.write(json.dumps({"hole_attestation": str(path)}) + "\n")
        doc = schemas.load_json(path)
        code = code if code != EXIT_PASS or doc["verdict"] == "pass" else EXIT_FAIL
    if committed is not None:
        return report_comparison(committed, doc, mismatch)
    return code


def reproduction_of(doc: dict[str, Any], committed: dict[str, Any]) -> dict[str, Any]:
    """D-5: a reproduction as it is compared, step 9 and the declared fields copied from the
    committed record (neither is a function of the checked tree). ``check_reproduce.py`` uses
    the same function, so the laptop tool and the command cannot disagree."""
    return with_declared(attestation.with_step9(doc, committed), committed)


def report_comparison(
    committed: dict[str, Any], doc: dict[str, Any], mismatch: Diagnostic | None
) -> int:
    """Print D-5's comparison of ``doc`` with ``committed`` and answer its exit code."""
    differing = attestation.compare(committed, reproduction_of(doc, committed))
    result: dict[str, Any] = {
        "identical": not differing and mismatch is None,
        "differing_fields": differing,
    }
    if mismatch is not None:  # F07-T65: another gate's run is never the pinned gate's
        result["network_mismatch"] = mismatch.as_dict()
    sys.stdout.write(json.dumps(result) + "\n")
    return EXIT_PASS if result["identical"] else EXIT_FAIL


def born_proved_parent(graph: Path, commit: str, target: str | None, node: str) -> str | None:
    """F32-R6 (D-5 v3.49): the node whose partial ``commit`` merged, when ``node`` is a hole
    that partial may have made proved; ``None`` for every other ``--node``, which reproduces as
    it always has. A hole born proved has no directory at its merge commit (the post-merge job
    writes it afterwards), and the merge touches one node only, the parent (F07-R3), so both are
    read from the commit itself: the record under test never chooses its own reproduction, and
    its ``carried_by`` is compared rather than followed."""
    touched = {
        (located.target_id, located.node_id)
        for change in commit_changes(graph, commit)
        for located in [paths.locate(change.path)]
        if located is not None and located.node_id is not None
    }
    if len(touched) != 1:
        return None
    ((target_id, parent),) = touched
    if parent == node or (target is not None and target != target_id):
        return None
    where = f"{commit}:targets/{target_id}/nodes/{node}"
    if _git(graph, "cat-file", "-e", where).returncode == 0:
        return None  # a node of the tree at the commit: not born in this merge
    return parent


def reproduce_hole(  # noqa: PLR0913 — the run's facts, each named
    ctx: RunContext,
    verdict: pipeline.Verdict,
    partial_doc: dict[str, Any],
    *,
    hole: str,
    out_dir: Path,
    commit: str,
) -> Path:
    """F32-R6: the hole's record from its own run in the partial's replay, built exactly as the
    post-merge job builds it (``hole_record``), written to ``<out>/hole-attestations/<hole>.json``
    beside the partial's ``attestation.json``. Step 9 is the post-merge job's, not a replay's
    (D-5), so it is left for ``--compare`` to copy, as for any record."""
    runs: list[hole_proofs.Run] = list(verdict.data.get(hole_proofs.RUNS_KEY) or [])
    run = next((r for r in runs if r.node_id == hole), None)
    partial = verdict.data.get("partial")
    if run is None or not isinstance(partial, dict):
        msg = (
            f"{hole}: the partial merged at {commit} carried no checked proof for this node, so "
            f"it has no record of its own; reproduce {ctx.claim.node_id} instead"
        )
        raise CliError(msg)
    doc = hole_record(ctx, run, partial, partial_doc, commit)
    where = out_dir / postmerge.HOLE_ATTESTATIONS_DIR
    where.mkdir(parents=True, exist_ok=True)
    path = where / f"{hole}.json"
    path.write_bytes(schemas.canonical_json(doc))
    return path


def run_export_palomar(args: argparse.Namespace, settings: config.Settings) -> int:
    """F25-R8, R11 (D-10 v3.37): export ``--target`` at ``--commit`` as a wrapper repository
    under ``--out/<package>/``; with ``--check``, elaborate and judge it at the graph's pin and
    write ``local-check.json`` beside it. Exit 1 on a refusal or a failed check, with the
    diagnostic on stdout as JSON; nothing is written to the graph."""
    from opn_gate import palomar, palomar_check, palomar_export  # noqa: PLC0415 — only here

    graph, commit = _checkout_and_commit(args.graph, args.commit)
    out_dir = _out_dir(args.out, "opn-palomar-")
    # A checkout, not a bare tree: a parent whose revised child superseded a hole reads as
    # `stale` until F08-T10's lifting by commit ancestry says otherwise, and that needs the
    # history (the 2026-10-04 log; erdos-1050 at the first rehearsal, 2026-10-11).
    tree = out_dir / "tree"
    if not (tree / ".git").exists():
        subprocess.run(
            ["git", "-C", str(graph), "worktree", "add", "-q", "--detach", str(tree), commit],
            check=True,
            capture_output=True,
            env=git_environment(),
        )
    classification = None
    if args.classification:
        arxiv, _, msc = args.classification.partition(":")
        classification = {"arxiv": arxiv.split(","), "msc2020": [c for c in msc.split(",") if c]}
    try:
        exported = palomar_export.export(
            tree,
            args.target,
            graph_commit=commit,
            licence=args.licence,
            classification=classification,
        )
    except palomar_export.ExportError as exc:
        sys.stdout.write(json.dumps({"ok": False, "refused": exc.diagnostic.as_dict()}) + "\n")
        return EXIT_FAIL
    except graphmod.GraphError as exc:
        raise CliError(str(exc)) from exc
    project = out_dir / exported.package
    exported.write(project)
    summary: dict[str, Any] = {
        "ok": True,
        "target": args.target,
        "commit": commit,
        "package": exported.package,
        "project": str(project),
        "closure": list(exported.closure.order),
        "pruned": exported.closure.pruned,
        "check": None,
    }
    if args.check:
        try:
            tc_seam = toolchain.LocalToolchain.from_settings(settings)
            spec = exported.record
            tc = tc_seam.resolve(
                str(spec["lean_toolchain"]),
                install=bool(args.install),
                mathlib_sha=spec.get("mathlib_sha"),
            )
        except (toolchain.ToolchainMissingError, toolchain.ToolchainError) as exc:
            raise CliError(str(exc)) from exc
        report = palomar_check.local_check(
            tc_seam,
            tc,
            project,
            package=exported.package,
            decl=exported.decl,
            allowlist=list(
                exported.record.get("axiom_allowlist") or palomar.pins()["permitted_axioms"]
            ),
        )
        summary["check"] = report.as_dict()
        summary["ok"] = report.ok
    sys.stdout.write(json.dumps(summary, ensure_ascii=False) + "\n")
    return 0 if summary["ok"] else EXIT_FAIL


def run_palomar_port(args: argparse.Namespace, settings: config.Settings) -> int:
    """F25-R12: Stage B on a laptop or a runner with the registry's toolchain installed under
    elan (``elan toolchain install <toolchain>`` first). Writes ``port-report.json`` beside the
    project; exit 1 when a step failed, with the classified failures in the report."""
    from opn_gate import palomar_port  # noqa: PLC0415 — only this command

    project: Path = args.project.resolve()
    if not (project / "lakefile.toml").is_file():
        msg = f"{project} is not a Lake project"
        raise CliError(msg)
    try:
        elan = toolchain.find_elan(path_env=None, elan_home=settings.elan_home)
        prefix_proc = subprocess.run(
            [str(elan), "run", args.toolchain, "lean", "--print-prefix"],
            capture_output=True, text=True, check=False, timeout=600,
        )  # fmt: skip
    except toolchain.ToolchainMissingError as exc:
        raise CliError(str(exc)) from exc
    if prefix_proc.returncode != 0:
        msg = f"lean under {args.toolchain} failed: {prefix_proc.stderr.strip()[:300]}"
        raise CliError(msg)
    try:
        report = palomar_port.port(
            project,
            toolchain=args.toolchain,
            mathlib_rev=args.mathlib_rev,
            runner=palomar_port.ElanRunner(elan, args.toolchain),
            prefix=Path(prefix_proc.stdout.strip()),
            timeout_s=args.timeout,
            skip_update=args.skip_update,
            repairs=args.repairs.resolve() if args.repairs is not None else None,
        )
    except palomar_port.PortError as exc:
        sys.stdout.write(json.dumps({"ok": False, "refused": exc.diagnostic.as_dict()}) + "\n")
        return EXIT_FAIL
    sys.stdout.write(json.dumps(report.as_dict(), ensure_ascii=False) + "\n")
    return 0 if report.ok else EXIT_FAIL


def run_palomar_feed(args: argparse.Namespace, settings: config.Settings) -> int:
    """F25-R14 (D-10 v3.37): the feed watcher. Exit 0 with the report (candidates are
    information), 1 when the registry could not be read (a warning; nothing written), 2 on a
    usage error. Nothing is written to the graph: a proposal goes under ``--out``."""
    from opn_gate import palomar_feed  # noqa: PLC0415 — only here

    del settings
    graph = args.graph.resolve()
    if not (graph / "targets").is_dir():
        msg = f"{graph} has no targets/ directory"
        raise CliError(msg)
    if args.propose and (not args.contributor or args.out is None):
        msg = "--propose needs --contributor and --out"
        raise CliError(msg)
    if args.snapshot is not None and not args.snapshot.is_file():
        msg = f"cannot read --snapshot {args.snapshot}"
        raise CliError(msg)
    try:
        result = palomar_feed.run(
            graph,
            None if args.snapshot is not None and not args.drift else palomar_feed.default_host(),
            snapshot=args.snapshot,
            propose=args.propose,
            contributor=args.contributor,
            out=args.out,
            drift=args.drift,
        )
    except palomar_feed.FeedError as exc:
        raise CliError(str(exc)) from exc
    sys.stdout.write(result.render())
    return result.exit_code


def run_footprints(args: argparse.Namespace, settings: config.Settings) -> int:
    """F08-T27: measure each merged proof of ``--target`` whose record says nothing of what its
    term used, by steps 1, 2, 4 and 8 in the step-3 sandbox, and write the target's
    ``.footprint-cache.json`` into ``--out`` with what was there before. Nothing is written to
    the graph: a curator commits the file with the products it completes. Exit 1 when any proof
    could not be measured; the summary names each."""
    graph, commit = _checkout_and_commit(args.graph, args.commit)
    out_dir = _out_dir(args.out, "opn-footprints-")
    tree = export_tree(graph, commit, out_dir / "tree")

    def make(node_id: str, run_out: Path) -> RunContext:
        ctx = _sandboxed_context(
            graph,
            commit,
            run_out,
            target=args.target,
            node=node_id,
            settings=settings,
            image=args.image,
            no_build=args.no_build,
        )
        ctx.changes = None  # the node's merged proof as the tree holds it, not the commit's diff
        return ctx

    try:
        outcomes = footprints.measure(tree, args.target, make, out_dir / "runs")
        existing = graphmod.load_footprint_cache(tree / "targets" / args.target)
    except graphmod.GraphError as exc:
        raise CliError(str(exc)) from exc
    cache_path = out_dir / graphmod.FOOTPRINT_CACHE
    cache_path.write_bytes(footprints.merged_cache(existing, outcomes))
    failed = [o.as_dict() for o in outcomes if o.nodes is None]
    summary = {
        "target": args.target,
        "commit": commit,
        "measured": sum(1 for o in outcomes if o.nodes is not None),
        "failed": failed,
        "cache": str(cache_path),
        "outcomes": [o.as_dict() for o in outcomes],
    }
    sys.stdout.write(json.dumps(summary, ensure_ascii=False) + "\n")
    return EXIT_FAIL if failed else EXIT_PASS


def run_lemmas_backfill(args: argparse.Namespace, settings: config.Settings) -> int:
    """F08-T41 (D-12 v3.38): re-extract every merged partial of ``--target`` at the checkout's
    HEAD, by steps 1, 2 and 4 in the step-3 sandbox, and write into the *checkout* the lemma
    edges the record lacks (``META.yaml``'s ``lemmas`` and the regenerated ``Context.lean``), as
    the post-merge writer records them today. Prints ``{written, unchanged, failed}``; a curator
    commits what was written. Exit 1 when any partial could not be re-extracted; nothing is
    written for it. Idempotent: a second run reports every edge ``unchanged``."""
    graph, commit = _checkout_and_commit(args.graph, "HEAD")
    out_dir = _out_dir(args.out, "opn-lemmas-backfill-")

    def make(node_id: str, run_out: Path) -> RunContext:
        return _sandboxed_context(
            graph,
            commit,
            run_out,
            target=args.target,
            node=node_id,
            settings=settings,
            image=args.image,
            no_build=args.no_build,
        )

    try:
        report = lemma_backfill.backfill(graph, args.target, make, out_dir / "runs")
    except graphmod.GraphError as exc:
        raise CliError(str(exc)) from exc
    summary = {"target": args.target, "commit": commit, **report.as_dict()}
    sys.stdout.write(json.dumps(summary, ensure_ascii=False) + "\n")
    return EXIT_FAIL if report.failed else EXIT_PASS


def run_outline(args: argparse.Namespace, settings: config.Settings) -> int:
    """F19-T4, T5: outline every merged proof artifact of ``--target`` (or ``--all``) at
    ``--commit`` that has no ``targets/<id>/outlines/<hash>.json`` in that tree or under
    ``--dest`` (default: the checkout itself), building and extracting each in the step-3
    sandbox (R6). One JSON report on stdout names every artifact written, already present, or
    failed with its reason (R5); a failure writes nothing for that artifact and stops no other.
    Exit 1 when the report names a failure, 0 otherwise. The image is resolved only for a target
    with something to extract."""
    graph, commit = _checkout_and_commit(args.graph, args.commit)
    running = running_network_commit().commit
    if running is None:
        msg = "the running gate is not a git checkout, so no outline could name its gate commit"
        raise CliError(msg)
    out_dir = _out_dir(args.out, "opn-outline-")
    tree = export_tree(graph, commit, out_dir / "tree")
    if args.target is not None:
        if not layout.gate_spec_path(tree, args.target).is_file():
            msg = f"target {args.target!r} has no gate-spec.json at {commit[:12]}"
            raise CliError(msg)
        targets = [args.target]
    else:
        targets = outline_graph.target_ids(tree)
    dest = (args.dest or graph).resolve()
    images: dict[str, str] = {}

    def toolchain_for(spec: Any, workdir: Path) -> toolchain.Toolchain:
        key = json.dumps(
            [spec.get("devcontainer_ref"), spec["lean_toolchain"], spec.get("mathlib_sha")]
        )
        if key not in images:
            images[key] = args.image or ensure_image(dict(spec), build=not args.no_build)
        workdir.mkdir(parents=True, exist_ok=True)
        return sandbox.SandboxToolchain(
            images[key], sandbox.Caps.from_spec(dict(spec)), read_write=[workdir]
        )

    report = outline_graph.run(
        tree,
        targets,
        dest=dest,
        work=out_dir / "work",
        toolchain_for=toolchain_for,
        gate=running,
        caps=outline.Caps.from_settings(settings),
    )
    doc = {"commit": commit, "gate": running, "dest": str(dest), **report.as_dict()}
    sys.stdout.write(json.dumps(doc, ensure_ascii=False) + "\n")
    return EXIT_FAIL if report.failed else EXIT_PASS


def run_close(args: argparse.Namespace, settings: config.Settings) -> int:
    """F28-T9 (D-12 v3.42): close every node of ``--target`` (or of ``--all`` targets) whose
    inputs are proved at ``--commit``, one target at a time in the step-3 sandbox: each join is
    kernel-checked, and each record (``closure.json``, unsigned) is written into the checkout
    beside its node, for the post-merge job to sign and commit. A whole chain closes in one run.
    One JSON report on stdout; exit 1 when a join failed (it is named, and changes nothing). No
    sandbox is started for a target with nothing ready."""
    del settings
    graph, commit = _checkout_and_commit(args.graph, args.commit)
    out_dir = _out_dir(args.out, "opn-close-")
    # F28-T12: a checkout of the commit, not ``git archive``: a parent whose hole was revised
    # reads `stale` until F08-T10's lifting by commit ancestry says otherwise, and without the
    # history the sweep saw erdos-1050's proved root as closable and joined it on every merge.
    with history_tree(graph, commit, out_dir / "tree") as tree:
        report, failed = _close_targets(args, graph, commit, tree, out_dir)
    sys.stdout.write(json.dumps({"commit": commit, "results": report}, ensure_ascii=False) + "\n")
    return EXIT_FAIL if failed else EXIT_PASS


def _close_targets(
    args: argparse.Namespace, graph: Path, commit: str, tree: Path, out_dir: Path
) -> tuple[list[dict[str, Any]], bool]:
    """``run_close``'s sweep over ``tree`` (a checkout of ``commit``): the report, and whether any
    join failed."""
    targets = [args.target] if args.target is not None else outline_graph.target_ids(tree)
    report: list[dict[str, Any]] = []
    failed = False
    for target_id in targets:
        spec_path = layout.gate_spec_path(tree, target_id)
        if not spec_path.is_file():
            msg = f"target {target_id!r} has no gate-spec.json at {commit[:12]}"
            raise CliError(msg)
        try:
            tg = graphmod.load_target(tree, target_id)
            ready = [
                c
                for c in closing.closable(products.graph_doc(tg, None))
                if c.ready and tg.nodes[c.node].closure is None  # closed: it waits for a voucher
            ]
        except (graphmod.GraphError, schemas.SchemaError) as exc:
            report.append({"target": target_id, "error": str(exc)})
            continue
        if not ready:
            continue
        spec = schemas.load_json(spec_path, "gate-spec/v1")
        workdir = out_dir / "work" / target_id
        workdir.mkdir(parents=True, exist_ok=True)
        image = args.image or ensure_image(dict(spec), build=not args.no_build)
        seam = sandbox.SandboxToolchain(
            image, sandbox.Caps.from_spec(dict(spec)), read_write=[workdir]
        )
        tc = seam.resolve(
            str(spec["lean_toolchain"]),
            mathlib_sha=str(spec["mathlib_sha"]) if spec.get("mathlib_sha") else None,
        )
        facts = close.Facts(
            graph_commit=commit,
            network_commit=str(spec.get("network_commit") or "") or None,
            lean_toolchain=str(spec["lean_toolchain"]),
            mathlib_sha=str(spec["mathlib_sha"]) if spec.get("mathlib_sha") else None,
            timestamp=attestation.utc_now().strftime(bounce.TIMESTAMP_FORMAT),
        )
        results = close.sweep(
            seam, tc, tree, target_id, workdir,
            facts=facts, timeout_s=float(spec["step3_caps"]["wallclock_s"]),
        )  # fmt: skip
        for r in results:
            entry = r.as_dict()
            if r.record is not None:
                dest = layout.graph_nodes_dir(graph, target_id) / r.node
                entry["written"] = closure.write(dest, r.record).relative_to(graph).as_posix()
            else:
                failed = True
            report.append(entry)
    return report, failed


def run_gate(args: argparse.Namespace, settings: config.Settings) -> int:
    """The authoritative run: bounce rule, then steps 1, 2 and 4-8 in the sandbox (hosted)."""
    graph, head = _checkout_and_commit(args.graph, args.head)
    base = _git(graph, "rev-parse", "--verify", f"{args.base}^{{commit}}").stdout.strip()
    if not base:
        msg = f"unknown base {args.base!r}"
        raise CliError(msg)
    pr_body = _read_flag_file(args.pr_body_file, "--pr-body-file")
    out_dir = _out_dir(args.out, "opn-gate-")
    ctx = _sandboxed_context(
        graph,
        head,
        out_dir,
        target=args.target,
        node=args.node,
        settings=settings,
        image=args.image,
        no_build=args.no_build,
    )
    diff = _git(graph, "diff", "--name-status", "--no-renames", base, head)
    ctx.changes = paths.changes_from_name_status(diff.stdout)
    node_dir = layout.graph_nodes_dir(ctx.graph_root, args.target) / args.node
    statement = node_dir / "Statement.lean"
    policy = bounce.PrecheckPolicy(
        pr_body=pr_body,
        accepted_signatures=tuple(ctx.spec["accepted_precheck_signatures"]),
        max_age_s=int(ctx.spec["precheck_max_age_s"]),
        now=attestation.utc_now(),
        node_id=args.node,
        statement_hash=schemas.content_hash(statement.read_bytes()) if statement.is_file() else "",
    )
    fetched = attach_cache(ctx, graph, head, out_dir)
    verdict = pipeline.run_submission(ctx, precheck=policy)
    block = submissionmod.extract(pr_body)
    doc = attestation.build(
        ctx, verdict, graph_commit=head, tooling=submissionmod.tooling(block), submission=block
    )
    doc = declare_submitter(doc, settings.pr_author)
    return emit(verdict, doc, out_dir, settings, olean_cache=cache_report(ctx, fetched))


def run_classify(args: argparse.Namespace, settings: config.Settings) -> int:
    """F07-R3: what kind of pull request this is, and — for the kinds that build nothing — the
    whole of their checking (R9, R10).

    The workflow runs this before it decides whether to spend a sandbox on the diff: an append or
    an explainer is finished here, a proof or a partial goes on to ``gate``. Exit 0 means the
    classification stands and every check that applies to it passed; 1 means it is refused, with
    every reason in ``problems``.
    """
    graph, head = _checkout_and_commit(args.graph, args.head)
    base = _git(graph, "rev-parse", "--verify", f"{args.base}^{{commit}}").stdout.strip()
    if not base:
        msg = f"unknown base {args.base!r}"
        raise CliError(msg)
    diff = _git(graph, "diff", "--name-status", "--no-renames", base, head)
    try:
        curators = modes.load_curators(graph)
    except modes.CuratorsError as exc:
        raise CliError(str(exc)) from exc
    classification = modes.classify(
        paths.changes_from_name_status(diff.stdout),
        author=args.author or settings.pr_author,
        curators=curators,
        # F20-R7: what a withdrawal withdraws is read from the checkout; F20-T6: a pull request
        # the service opened acts for the author its records name.
        graph_root=graph,
        service_login=settings.service_login,
    )
    # D-4 v3.11 (F07-T17): step 9 for a proof or a partial is the root's certificate or registry
    # provenance where it has one, read from this checkout; the workflow reads the two published
    # fields with a default, so a pin that predates them keeps asking for a review.
    classification = modes.with_statement_review(
        graph, classification, minimum=settings.step9_min_score
    )
    problems = list(classification.problems)
    if classification.ok:
        problems.extend(modes.check(graph, classification, base=base_reader(graph, base)))
    summary = classification.as_dict()
    summary["problems"] = [d.as_dict(settings.diagnostic_max_bytes) for d in problems]
    summary["ok"] = classification.ok and not problems
    # F20-R5: what the gate says without refusing; the workflow reads only ``ok``.
    summary["warnings"] = (
        [d.as_dict(settings.diagnostic_max_bytes) for d in modes.warnings(graph, classification)]
        if classification.ok
        else []
    )
    # F08-R6, R7: an append that carries a Lean exhibit still needs the sandbox, for that alone.
    carrying = modes.exhibits(graph, classification) if classification.ok else []
    summary["exhibits"] = [loc.path for loc in carrying]
    # F11-R15: a definition added after intake is Lean nobody has elaborated, and no other step
    # of a curator pull request starts a sandbox. It asks for the one the workflow already has
    # (``exhibits``), so the route is closed on any pin that classifies it at all (Q35).
    definitions = (
        sorted(loc.path for loc in classification.located if loc.role == "definition")
        if classification.mode == "curator"
        else []
    )
    summary["definitions"] = definitions
    summary["needs_exhibits"] = bool(carrying) or bool(definitions)
    # F12-T8: a QA record's claimed passes are re-run in the sandbox (``qa-rerun``). The workflow
    # reads the flag with a default, so a pin that predates it skips the step.
    records = qa_rerun.records_in(classification.located) if classification.ok else []
    summary["qa_records"] = records
    summary["needs_qa_rerun"] = bool(records)
    # F26-T17 (R8): a pair-proof record's Lean is contributor Lean, judged in the step-3 sandbox
    # by ``pair-proofs`` once every check here has passed. The workflow reads the flag with a
    # default, so a pin that predates it skips the step; a pin that knows it and a workflow
    # that does not would merge the record unjudged, so the workflow's step lands first.
    pair_records = (
        sorted(loc.path for loc in classification.located if loc.role == "pair-proof")
        if summary["ok"] and classification.mode == "pair-proof"
        else []
    )
    summary["pair_proofs"] = pair_records
    summary["needs_pair_proof"] = bool(pair_records)
    sys.stdout.write(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    if not summary["ok"]:
        for d in problems:
            sys.stderr.write(f"opn-gate: {d.code}: {d.message}\n")
    return EXIT_PASS if summary["ok"] else EXIT_FAIL


def run_exhibits(args: argparse.Namespace, settings: config.Settings) -> int:
    """F08-R6, R7: elaborate every exhibit the pull request's appended records carry.

    Contributor Lean, so ``--sandbox`` on the authoritative gate (C9). Exit 0 when every exhibit
    elaborates, 1 when one does not, naming it; a diff that is not an append is a usage error,
    because this command is the append mode's build and nothing else's.
    """
    graph, head = _checkout_and_commit(args.graph, args.head)
    base = _git(graph, "rev-parse", "--verify", f"{args.base}^{{commit}}").stdout.strip()
    if not base:
        msg = f"unknown base {args.base!r}"
        raise CliError(msg)
    diff = _git(graph, "diff", "--name-status", "--no-renames", base, head)
    changes = paths.changes_from_name_status(diff.stdout)
    classification = modes.classify(changes)
    # F11-R15: new definitions alone are the one other diff this sandbox step serves. The step
    # is told no author, so the shape is read without one; ``classify`` has already asked who.
    definitions = modes.definitions_added(changes)
    if definitions is None and (classification.mode != "append" or not classification.target_id):
        msg = f"exhibits belong to append mode; this diff is {classification.mode!r}"
        raise CliError(msg)
    target_id = str(definitions[0].target_id if definitions else classification.target_id)
    records = [] if definitions else modes.exhibits(graph, classification)
    out_dir = _out_dir(args.out, "opn-exhibits-")
    workdir = out_dir / "work"
    spec_path = layout.gate_spec_path(graph, target_id)
    try:
        spec = schemas.load_json(spec_path, "gate-spec/v1")
    except schemas.SchemaError as exc:
        msg = f"cannot load {spec_path}: {exc}"
        raise CliError(msg) from exc
    tc: toolchain.Toolchain
    if args.sandbox:
        tag = args.image or ensure_image(spec, build=not args.no_build)
        tc = sandbox.SandboxToolchain(tag, sandbox.Caps.from_spec(spec), read_write=[workdir])
    else:
        try:
            tc = toolchain.LocalToolchain.from_settings(settings)
        except toolchain.ToolchainMissingError as exc:
            raise CliError(str(exc)) from exc
    ctx = RunContext(
        graph_root=graph,
        claim=Claim(target_id, classification.node_id or ""),
        spec=spec,
        gate_spec_hash=schemas.content_hash(spec_path.read_bytes()),
        changes=None,
        workdir=workdir,
        toolchain=tc,
        settings=settings,
        install_toolchain=bool(args.install) and not args.sandbox,
    )
    problems = (
        _elaborate_definitions(ctx, spec_path.parent) if definitions else exhibits.run(ctx, records)
    )
    summary: dict[str, Any] = {
        "ok": not problems,
        "exhibits": [loc.path for loc in records],
        "sandboxed": bool(args.sandbox),
        "problems": [d.as_dict(settings.diagnostic_max_bytes) for d in problems],
    }
    if definitions:
        summary["definitions"] = sorted(loc.path for loc in definitions)
    (out_dir / "exhibits.json").write_bytes(schemas.canonical_json(summary))
    sys.stdout.write(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    for d in problems:
        sys.stderr.write(f"opn-gate: {d.code}: {d.message}\n")
    return EXIT_PASS if not problems else EXIT_FAIL


def run_pair_proofs(args: argparse.Namespace, settings: config.Settings) -> int:
    """F26-T17 (R8): judge the one pair-proof record the pull request adds
    (``pair_proof_check.verdict``), in the step-3 sandbox on the authoritative gate (C9).

    The record is re-read from the checkout at the merge commit and held to the tree again
    (``pair_proof_check.admissible``), so the Lean judged is the Lean of a record the tree takes
    whatever the classify step printed. The graph modules the candidates import are built from
    the graph first (F26-Q21). Writes ``pair-proofs.json`` under ``--out`` and prints it; exit 0
    when the verdict passes, 1 when it refuses, naming the code. A diff that is not a pair-proof
    pull request is a usage error: this command is that mode's build and nothing else's."""
    graph, head = _checkout_and_commit(args.graph, args.head)
    base = _git(graph, "rev-parse", "--verify", f"{args.base}^{{commit}}").stdout.strip()
    if not base:
        msg = f"unknown base {args.base!r}"
        raise CliError(msg)
    diff = _git(graph, "diff", "--name-status", "--no-renames", base, head)
    classification = modes.classify(paths.changes_from_name_status(diff.stdout))
    records = [loc for loc in classification.located if loc.role == "pair-proof"]
    if classification.mode != "pair-proof" or len(records) != 1:
        msg = (
            "pair-proofs belongs to a pull request adding one pair-proof record; this diff is "
            f"{classification.mode!r}"
        )
        raise CliError(msg)
    (located,) = records
    target_dir = graph / "targets" / located.target_id
    out_dir = _out_dir(args.out, "opn-pair-proofs-")
    workdir = out_dir / "work"
    summary: dict[str, Any] = {
        "ok": False,
        "record": located.path,
        "sandboxed": bool(args.sandbox),
        "verdict": None,
        "problems": [],
    }
    problem = _pair_proof_problem(graph, located)
    inputs = None
    if problem is None:
        doc = yaml.safe_load((graph / located.path).read_text(encoding="utf-8"))
        got = pair_proof_check.admissible(target_dir, doc, own=PurePosixPath(located.path).name)
        problem, inputs = (got, None) if isinstance(got, Diagnostic) else (None, got)
    if inputs is not None:
        spec_path = layout.gate_spec_path(graph, located.target_id)
        try:
            spec = schemas.load_json(spec_path, "gate-spec/v1")
        except schemas.SchemaError as exc:
            msg = f"cannot load {spec_path}: {exc}"
            raise CliError(msg) from exc
        tc = _pair_proof_toolchain(args, settings, spec, workdir)
        ctx = RunContext(
            graph_root=graph,
            claim=Claim(located.target_id, ""),
            spec=spec,
            gate_spec_hash=schemas.content_hash(spec_path.read_bytes()),
            changes=None,
            workdir=workdir,
            toolchain=tc,
            settings=settings,
            install_toolchain=bool(args.install) and not args.sandbox,
        )
        resolved = ToolchainStep().run(ctx)
        if not resolved.ok:
            assert resolved.diagnostic is not None
            problem = resolved.diagnostic
        else:
            verdict, problem = _pair_proof_verdict(ctx, target_dir, inputs)
            summary["verdict"] = None if verdict is None else verdict.as_dict()
    if problem is not None:
        summary["problems"] = [problem.as_dict(settings.diagnostic_max_bytes)]
    summary["ok"] = problem is None
    (out_dir / "pair-proofs.json").write_bytes(schemas.canonical_json(summary))
    sys.stdout.write(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    if problem is not None:
        sys.stderr.write(f"opn-gate: {problem.code}: {problem.message}\n")
    return EXIT_PASS if problem is None else EXIT_FAIL


def _pair_proof_problem(graph: Path, located: paths.Located) -> Diagnostic | None:
    """The record's own rules the classify step applied: it validates and is named for itself."""
    data = (graph / located.path).read_bytes()
    found = modes._check_schema(located, data, code="record-invalid")
    if found:
        return found[0]
    doc = modes._document(located, data)
    if isinstance(doc, Diagnostic):
        return doc
    return pair_proof_check.name_problem(doc, PurePosixPath(located.path).name)


def _pair_proof_toolchain(
    args: argparse.Namespace, settings: config.Settings, spec: dict[str, Any], workdir: Path
) -> toolchain.Toolchain:
    """The step-3 sandbox with the work directory read-write (each verdict call narrows it,
    ``judging.confined``), or the local toolchain without ``--sandbox``."""
    if args.sandbox:
        tag = args.image or ensure_image(spec, build=not args.no_build)
        workdir.mkdir(parents=True, exist_ok=True)
        return sandbox.SandboxToolchain(tag, sandbox.Caps.from_spec(spec), read_write=[workdir])
    try:
        return toolchain.LocalToolchain.from_settings(settings)
    except toolchain.ToolchainMissingError as exc:
        raise CliError(str(exc)) from exc


def _pair_proof_verdict(
    ctx: RunContext, target_dir: Path, inputs: pair_proof_check.Inputs
) -> tuple[pair_proof_check.Verdict | None, Diagnostic | None]:
    """The graph modules the candidates import, built once (F26-Q21), then the verdict."""
    resolved: toolchain.ResolvedToolchain = ctx.data["toolchain"]
    sources = review_lean.graph_sources(target_dir, list(inputs.imports))
    if isinstance(sources, str):
        return None, Diagnostic(
            "pair-proof-unchecked",
            f"the pair proof could not be checked, so it is not accepted: {sources}",
            {},
        )
    runner = review_lean.Runner(ctx.toolchain, resolved, ctx.workdir, budget_s=ctx.wallclock_s)
    built = runner.build_graph_modules(sources)
    if built is not None:
        return None, Diagnostic(
            "pair-proof-unchecked",
            f"the pair proof could not be checked, so it is not accepted: {built}",
            {},
        )
    verdict = pair_proof_check.verdict(
        ctx.toolchain,
        resolved,
        inputs.text,
        inputs.tmpl,
        first=inputs.first,
        kind=inputs.kind,
        workdir=ctx.workdir / "pair-proof",
        graph_build=runner.graph_build,
        timeout_s=ctx.wallclock_s,
    )
    return verdict, verdict.diagnostic


def _elaborate_definitions(ctx: RunContext, target_dir: Path) -> list[Diagnostic]:
    """F11-R15: every definition of the target, on the merged tree, in import order — the same
    build every later Context will start with (``defs.compile_all``), so a definition that merges
    is one the target still builds with. The first failure is the answer, in the existing
    ``defs-*`` diagnostics."""
    resolved = ToolchainStep().run(ctx)
    if not resolved.ok:
        assert resolved.diagnostic is not None
        return [resolved.diagnostic]
    tc: toolchain.ResolvedToolchain = ctx.data["toolchain"]
    problem = defs.compile_all(
        ctx.toolchain, tc, target_dir, ctx.workdir, timeout_s=ctx.wallclock_s
    )
    return [] if problem is None else [problem]


def run_qa_rerun(args: argparse.Namespace, settings: config.Settings) -> int:
    """F12-T8 (finding D3): re-run every compile and screen a QA record in the pull request says
    passed without an exhibit, on the tree at head, and exit 1 naming each row the re-run does
    not also pass (``opn_gate.qa_rerun``).

    Contributor-shaped Lean either way — the screens try to prove False — so ``--sandbox`` on the
    authoritative gate (C9). The re-run writes into a copy of the tree under ``--out``, never into
    the checkout; a record with nothing to re-run starts no toolchain. A diff that adds no QA
    record is a usage error: this command is that record's check and nothing else's.
    """
    graph, head = _checkout_and_commit(args.graph, args.head)
    base = _git(graph, "rev-parse", "--verify", f"{args.base}^{{commit}}").stdout.strip()
    if not base:
        msg = f"unknown base {args.base!r}"
        raise CliError(msg)
    date = _intake_date(args)
    diff = _git(graph, "diff", "--name-status", "--no-renames", base, head)
    located = [
        where
        for change in paths.changes_from_name_status(diff.stdout)
        if (where := paths.locate(change.path)) is not None
    ]
    records = qa_rerun.records_in(located)
    if not records:
        msg = "this diff adds no QA record (targets/<id>/qa/<subject>-<n>.yaml); nothing to re-run"
        raise CliError(msg)
    out_dir = _out_dir(args.out, "opn-qa-rerun-")
    workdir = out_dir / "work"
    seams: dict[str, toolchain.Toolchain] = {}

    def rerun(target_id: str, subject: str) -> list[qa.Row]:
        copy = qa_rerun.head_copy(graph, out_dir / "head")
        if target_id not in seams:
            seams[target_id] = _rerun_toolchain(args, settings, copy, target_id, workdir)
        ctx = qa_rerun.context(
            copy,
            target_id,
            seams[target_id],
            workdir,
            settings,
            install=bool(args.install) and not args.sandbox,
        )
        return qa_rerun.rerun_subject(
            ctx,
            subject,
            date=date,
            attempt_budget_s=settings.qa_attempt_budget_s,
            subject_budget_s=settings.qa_subject_budget_s,
        )

    report = qa_rerun.verify(graph, records, rerun)
    summary = {**report.as_dict(settings.diagnostic_max_bytes), "sandboxed": bool(args.sandbox)}
    (out_dir / "qa-rerun.json").write_bytes(schemas.canonical_json(summary))
    sys.stdout.write(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    for d in report.problems:
        sys.stderr.write(f"opn-gate: {d.code}: {d.message}\n")
    return EXIT_PASS if report.ok else EXIT_FAIL


def _rerun_toolchain(
    args: argparse.Namespace,
    settings: config.Settings,
    copy: Path,
    target_id: str,
    workdir: Path,
) -> toolchain.Toolchain:
    """The seam ``qa screen --sandbox`` builds (``node_context``), over the head copy: the root
    read-only and the work directory read-write."""
    spec_path = layout.gate_spec_path(copy, target_id)
    try:
        spec = schemas.load_json(spec_path, "gate-spec/v1")
    except schemas.SchemaError as exc:
        msg = f"cannot load {spec_path}: {exc}"
        raise CliError(msg) from exc
    if args.sandbox:
        tag = args.image or ensure_image(spec, build=not args.no_build)
        root = layout.graph_nodes_dir(copy, target_id) / qa.root_node(copy / "targets" / target_id)
        return sandbox.SandboxToolchain(
            tag, sandbox.Caps.from_spec(spec), read_only=[root], read_write=[workdir]
        )
    try:
        return toolchain.LocalToolchain.from_settings(settings)
    except toolchain.ToolchainMissingError as exc:
        raise CliError(str(exc)) from exc


def library_scanner(
    graph: Path, out_dir: Path | None, args: argparse.Namespace, settings: config.Settings
) -> products.Scanner | None:
    """F03-R6 on a Mathlib-pinned graph (F11-R6): the statement scan that reads a node's Mathlib
    constants runs *inside the step-3 image*, because a statement elaborates arbitrary code
    (C9) — and it runs there whether or not anyone asked, since there is no legitimate
    host-side choice to offer. A graph with no Mathlib pin has no library tags to scan for and
    gets no scanner, exactly as before, so the tutorial graph's post-merge job is untouched.
    """
    pinned = [
        (t, spec)
        for t in products.target_ids(graph)
        for spec in [schemas.load_json(layout.gate_spec_path(graph, t), "gate-spec/v1")]
        if spec["mathlib_sha"] is not None
    ]
    if not pinned:
        return None
    work_root = (out_dir or Path(tempfile.mkdtemp(prefix="opn-products-"))) / "scan"
    toolchains: dict[str, tuple[sandbox.SandboxToolchain, toolchain.ResolvedToolchain]] = {}

    def scan(node: graphmod.NodeFacts) -> list[str]:
        if node.target_id not in toolchains:
            spec = dict(pinned)[node.target_id]
            tag = getattr(args, "image", None) or ensure_image(
                spec, build=not getattr(args, "no_build", False)
            )
            workdir = work_root / node.target_id
            tc = sandbox.SandboxToolchain(
                tag,
                sandbox.Caps.from_spec(spec),
                read_only=[layout.gate_spec_path(graph, node.target_id).parent],
                read_write=[workdir],
            )
            resolved = tc.resolve(str(spec["lean_toolchain"]), mathlib_sha=str(spec["mathlib_sha"]))
            problem = defs.compile_all(
                tc,
                resolved,
                layout.gate_spec_path(graph, node.target_id).parent,
                workdir,
                timeout_s=float(spec["step3_caps"]["wallclock_s"]),
            )
            if problem is not None:
                raise graphmod.GraphError(f"{node.target_id}: {problem.message}")
            toolchains[node.target_id] = (tc, resolved)
        tc, resolved = toolchains[node.target_id]
        return products.scan_statement(tc, resolved, node, work_root / node.target_id)

    return scan


def run_postmerge(args: argparse.Namespace, settings: config.Settings) -> int:
    """Re-derive on the merge commit and record step 9; signing is the separate `sign` step."""
    graph, commit = _checkout_and_commit(args.graph, args.commit)
    # The flags are checked before the sandbox is spent on the run (F08-Q18).
    try:
        review = postmerge.review_block(
            args.review_kind, reviewer=args.reviewer, reference=args.review_reference
        )
    except ValueError as exc:
        raise CliError(str(exc)) from exc
    bodies = [_read_flag_file(p, "--approval-body-file") for p in args.approval_body_file]
    pr_body = _read_flag_file(args.pr_body_file, "--pr-body-file") if args.pr_body_file else ""
    # F07-T65: the job that checked the network out at the pin says which commit that was; a
    # job that does not say is not checked (the graph's workflow sets it from a later re-pin).
    expected = config.load().network_commit
    if expected:
        mismatch = network_mismatch(expected, running_network_commit(), check_dirty=False)
        if mismatch is not None:
            return refuse_network_mismatch(mismatch)
    out_dir = _out_dir(args.out, "opn-postmerge-")
    ctx = _sandboxed_context(
        graph,
        commit,
        out_dir,
        target=args.target,
        node=args.node,
        settings=settings,
        image=args.image,
        no_build=args.no_build,
    )
    # F07-T14: the record names the precheck the merge consumed and the submission it declared;
    # the bounce rule itself was the gate run's, so none is re-applied here (Q21).
    ctx.data["precheck_attestation"] = bounce.consumed(pr_body)
    verdict = pipeline.run_submission(ctx)
    block = submissionmod.extract(pr_body)
    doc = attestation.build(
        ctx, verdict, graph_commit=commit, tooling=submissionmod.tooling(block), submission=block
    )
    doc = declare_submitter(doc, args.author or settings.pr_author)
    doc = postmerge.record_step9(doc, merge_commit=commit, review=review)
    refusal = postmerge.check_waiver(doc, bodies)
    if refusal is not None:  # F02-R9: refuse to attest; nothing is written
        sys.stdout.write(json.dumps({"verdict": "refused", "diagnostic": refusal.as_dict()}) + "\n")
        sys.stderr.write(f"opn-gate: {refusal.message}\n")
        return EXIT_FAIL
    if verdict.ok and args.apply_partial and verdict.data.get(hole_proofs.DATA_KEY):
        # F32-Q10: a carried proof is attested only against the node the writer will write, so
        # the writer's plan on the checkout is checked before anything is emitted.
        preflight_carried_proofs(ctx, verdict, graph)
    code = emit(verdict, doc, out_dir, settings)
    if code != EXIT_PASS:
        sys.stderr.write("opn-gate: the merged commit does not pass the gate; not attesting\n")
        return code
    if args.apply_partial:
        written = write_hole_attestations(ctx, verdict, doc, out_dir, commit)
        applied = apply_merged_partial(ctx, verdict, graph, commit, args)
        if applied is not None:
            sys.stdout.write(json.dumps({"partial": applied.as_dict()}) + "\n")
        if written:
            sys.stdout.write(json.dumps({"hole_attestations": written}) + "\n")
    return code


def hole_review(tree: Path, target_id: str) -> dict[str, Any]:
    """F32-R5: the step-9 block a proof of a hole's node would carry. Step 9 is asked only of an
    artifact that settles the root (D-4 v3.20), and a hole never does: ``calibration`` on a
    calibration target, ``intermediate`` everywhere else (as ``modes.statement_basis`` answers
    for any node below the root)."""
    from opn_gate import intake  # noqa: PLC0415 — intake imports modes

    target_dir = layout.gate_spec_path(tree, target_id).parent
    try:
        calibration = intake.is_calibration(intake.load_doc(target_dir))
    except (ValueError, OSError) as exc:  # a graph defect: a hole is never the root either way
        sys.stderr.write(f"opn-gate: {target_dir.name}: target record does not load: {exc}\n")
        calibration = False
    return postmerge.review_block("calibration" if calibration else "intermediate")


def write_hole_attestations(
    ctx: RunContext,
    verdict: pipeline.Verdict,
    partial_doc: dict[str, Any],
    out_dir: Path,
    commit: str,
) -> list[str]:
    """F32-R5 (D-5 v3.49): one unsigned record per hole the merge makes proved, each from its
    own run, written to ``<out>/hole-attestations/<node id>.json`` for the key step to sign as
    ``attestations/<NNNNNN>.<node id>.json`` (``postmerge.hole_attestation_path``). Answers the
    paths written; none when the partial carried no proof."""
    runs: list[hole_proofs.Run] = list(verdict.data.get(hole_proofs.RUNS_KEY) or [])
    partial = verdict.data.get("partial")
    if not runs or not isinstance(partial, dict):
        return []
    review = hole_review(ctx.graph_root, ctx.claim.target_id)
    where = out_dir / postmerge.HOLE_ATTESTATIONS_DIR
    where.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for run in runs:
        doc = hole_record(ctx, run, partial, partial_doc, commit)
        doc = postmerge.record_step9(doc, merge_commit=commit, review=review)
        path = where / f"{run.node_id}.json"
        path.write_bytes(schemas.canonical_json(doc))
        written.append(str(path))
    return written


def hole_record(
    ctx: RunContext,
    run: hole_proofs.Run,
    partial: dict[str, Any],
    partial_doc: dict[str, Any],
    commit: str,
) -> dict[str, Any]:
    """F32-R5 (D-5 v3.49): one hole's record before step 9, from its own run, its declared
    fields the partial's record's and ``carried_by`` the back-pointer by facts of the tree. The
    post-merge job and ``reproduce --node <hole>`` (R6) both build it here, so the two agree."""
    carried_by = {
        "node_id": ctx.claim.node_id,
        "assembly": {
            "path": str(partial["path"]),
            "artifact_hash": schemas.content_hash(Path(str(partial["file"])).read_bytes()),
        },
        "carried": {"path": run.path, "sha256": run.sha256},
    }
    return attestation.for_hole(
        run.ctx, run.verdict(), partial_doc, carried_by=carried_by, graph_commit=commit
    )


def preflight_carried_proofs(ctx: RunContext, verdict: pipeline.Verdict, graph: Path) -> None:
    """F32-Q10: ``postmerge.check_carried_proofs`` over the checkout the writer will write into,
    before anything is emitted; a refusal is the job's failure, visible, with nothing attested."""
    from opn_gate.steps import artifact as artifactmod  # noqa: PLC0415 — steps.base would cycle

    partial = verdict.data.get("partial")
    if not isinstance(partial, dict):
        return
    node_dir = layout.graph_nodes_dir(graph, ctx.claim.target_id) / ctx.claim.node_id
    holes = [
        artifactmod.Hole.of(h) for h in (verdict.data.get("artifact") or {}).get("holes") or []
    ]
    try:
        postmerge.check_carried_proofs(
            node_dir,
            holes,
            checked_proofs(verdict, node_dir),
            partial_text=(node_dir / str(partial["path"])).read_text(encoding="utf-8"),
            witnesses=checked_witnesses(verdict, node_dir),
        )
    except postmerge.GraphWriteError as exc:
        msg = f"not attesting this merge: {exc}"
        raise CliError(msg) from exc


def apply_merged_partial(
    ctx: RunContext,
    verdict: pipeline.Verdict,
    graph: Path,
    commit: str,
    args: argparse.Namespace,
) -> postmerge.PartialMerge | None:
    """F07-R6, dispatched (F11-T4): the children of a partial that just re-derived as passing,
    written into the *checkout* (the export the run used is a copy), and the assembly filed
    under ``attempts/`` as the record of who decomposed what.

    The pseudonym is the submission block's, from the pull request body (F07-R2, R13); a
    hand-opened pull request has no block and the login the workflow passes stands in. The
    stamp is the merge commit's time, so two merges of one node file distinct attempts.
    """
    partial = verdict.data.get("partial")
    artifact_doc = verdict.data.get("artifact") or {}
    if not isinstance(partial, dict) or artifact_doc.get("kind") not in ("partial", "reduction"):
        sys.stderr.write("opn-gate: --apply-partial given, but the merge was not a partial\n")
        return None
    from opn_gate.steps import artifact as artifactmod  # noqa: PLC0415 — steps.base would cycle

    holes = [artifactmod.Hole.of(h) for h in artifact_doc.get("holes") or []]
    node_dir = layout.graph_nodes_dir(graph, ctx.claim.target_id) / ctx.claim.node_id
    assembly = node_dir / str(partial["path"])
    if not assembly.is_file():
        msg = f"the merged assembly {assembly} is not in the checkout"
        raise CliError(msg)
    body = _read_flag_file(args.pr_body_file, "--pr-body-file") if args.pr_body_file else ""
    block = submissionmod.extract(body)
    pseudonym = attestation.submitter_of(block) or args.author
    if not pseudonym:
        msg = "--apply-partial needs the pull request body (--pr-body-file) or --author"
        raise CliError(msg)
    when = graphmod.commit_timestamp(graph, commit)
    stamp = when.replace("-", "").replace(":", "")
    try:
        return postmerge.apply_partial(
            node_dir,
            holes,
            partial_text=assembly.read_text(encoding="utf-8"),
            pseudonym=str(pseudonym),
            stamp=stamp,
            author=args.author,
            assembly_path=str(partial["path"]),
            model=submissionmod.tooling(block)["model"],  # R13: the block's declared model
            witnesses=checked_witnesses(verdict, node_dir),
            proofs=checked_proofs(verdict, node_dir),
        )
    except postmerge.GraphWriteError as exc:
        raise CliError(str(exc)) from exc


def checked_witnesses(verdict: pipeline.Verdict, node_dir: Path) -> dict[str, str]:
    """F07-R23 (D-29 v3.24): hole name -> the witness the merged partial carried for it, for
    exactly the witnesses this run's step 7 checked and nothing else. Read from the checkout
    (the run used an export of the same commit) and held to the hash step 7 recorded, so what
    is written into a child is what was checked, byte for byte."""
    out: dict[str, str] = {}
    for entry in verdict.data.get(carried.DATA_KEY) or []:
        path = node_dir / str(entry["path"])
        if not path.is_file():
            msg = f"the carried witness {path} is not in the checkout"
            raise CliError(msg)
        text = carried.read_file(path)
        if schemas.content_hash(text.encode("utf-8")) != entry["sha256"]:
            msg = f"{path} is not the carried witness step 7 checked ({entry['sha256'][:12]}…)"
            raise CliError(msg)
        out[str(entry["hole"])] = text
    return out


def checked_proofs(verdict: pipeline.Verdict, node_dir: Path) -> dict[str, postmerge.CheckedProof]:
    """F32-R4 (D-29 v3.49): hole name -> the proof this run checked for it, exactly the carried
    proofs whose every step passed and nothing else: the carried file read from the checkout and
    held to the hash the run recorded, and the composed ``Proof.lean`` the run built and checked,
    held to its recorded hash, so what is written into a child is what was checked, byte for
    byte (as ``checked_witnesses`` holds a witness)."""
    runs = {r.hole: r for r in verdict.data.get(hole_proofs.RUNS_KEY) or []}
    out: dict[str, postmerge.CheckedProof] = {}
    for entry in verdict.data.get(hole_proofs.DATA_KEY) or []:
        path = node_dir / str(entry["path"])
        if not path.is_file():
            msg = f"the carried proof {path} is not in the checkout"
            raise CliError(msg)
        if schemas.content_hash(carried.read_file(path).encode("utf-8")) != entry["sha256"]:
            msg = f"{path} is not the carried proof the run checked ({entry['sha256'][:12]}…)"
            raise CliError(msg)
        run = runs.get(str(entry["hole"]))
        if run is None or run.proof_sha256 != entry["proof_sha256"]:
            msg = f"the run kept no checked Proof.lean for the hole {entry['hole']}"
            raise CliError(msg)
        out[str(entry["hole"])] = postmerge.CheckedProof(str(entry["node"]), run.composed)
    return out


def run_admit(args: argparse.Namespace, settings: config.Settings) -> int:
    """F08-R1: the mechanical admission check over one node directory.

    Prints the verdict JSON — every check, in order, with the first failure named — and exits 0
    when the node may enter the graph, 1 when it may not. No attestation: admission decides
    whether a *statement* is well formed, which is not a claim about mathematics (D-29).
    """
    ctx = node_context(args, settings, prefix="opn-admit-", sandboxed=bool(args.sandbox))
    result = admit.run(ctx)
    summary = result.as_dict(settings.diagnostic_max_bytes)
    summary["node"] = ctx.claim.node_id
    summary["target"] = ctx.claim.target_id
    summary["sandboxed"] = bool(args.sandbox)
    for key in ("hazards", "relation", "relation_label", "statement_axioms", "witness"):
        if key in ctx.data:
            summary[key] = ctx.data[key]
    (ctx.workdir.parent / "admission.json").write_bytes(schemas.canonical_json(summary))
    sys.stdout.write(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    if not result.admitted and result.diagnostic is not None:
        sys.stderr.write(
            f"opn-gate: admission failed at {result.first_failing_check}: "
            f"{result.diagnostic.message}\n"
        )
    return EXIT_PASS if result.admitted else EXIT_FAIL


def node_context(
    args: argparse.Namespace, settings: config.Settings, *, prefix: str, sandboxed: bool = False
) -> RunContext:
    """A RunContext over one node directory in a graph checkout — no diff, no Proof.lean.

    ``sandboxed`` puts the toolchain inside the step-3 image with the same mounts the
    authoritative gate uses (F00-R5): the node read-only, the work directory read-write.
    """
    node_dir: Path = args.node_dir.resolve()
    parts = node_dir.parts
    if not node_dir.is_dir() or len(parts) < 4 or parts[-2] != "nodes" or parts[-4] != "targets":
        msg = f"{node_dir} is not a node directory (targets/<target>/nodes/<id>)"
        raise CliError(msg)
    graph = node_dir.parents[3]
    target_id = node_dir.parents[1].name
    spec_path = layout.gate_spec_path(graph, target_id)
    try:
        spec = schemas.load_json(spec_path, "gate-spec/v1")
    except schemas.SchemaError as exc:
        msg = f"cannot load {spec_path}: {exc}"
        raise CliError(msg) from exc
    out_dir = _out_dir(args.out, prefix)
    workdir = out_dir / "work"
    tc: toolchain.Toolchain
    if sandboxed:
        tag = getattr(args, "image", None) or ensure_image(
            spec, build=not getattr(args, "no_build", False)
        )
        tc = sandbox.SandboxToolchain(
            tag, sandbox.Caps.from_spec(spec), read_only=[node_dir], read_write=[workdir]
        )
    else:
        try:
            tc = toolchain.LocalToolchain.from_settings(settings)
        except toolchain.ToolchainMissingError as exc:
            raise CliError(str(exc)) from exc
    return RunContext(
        graph_root=graph,
        claim=Claim(target_id, node_dir.name),
        spec=spec,
        gate_spec_hash=schemas.content_hash(spec_path.read_bytes()),
        changes=None,
        workdir=workdir,
        toolchain=tc,
        settings=settings,
        install_toolchain=bool(args.install) and not sandboxed,
    )


def base_reader(graph: Path, base: str) -> modes.BaseReader:
    """What a path held at ``base`` (``git show``), or ``None`` when it did not exist there."""

    def read(path: str) -> bytes | None:
        proc = subprocess.run(
            ["git", "-C", str(graph), "show", f"{base}:{path}"],
            capture_output=True,
            check=False,
            env=git_environment(),
        )
        return proc.stdout if proc.returncode == 0 else None

    return read


def run_hazards(args: argparse.Namespace, settings: config.Settings) -> int:
    """F02-R7: step 6 alone over a node directory, for admission (F08) and proposers.

    Prints the verdict JSON plus a ``hazards`` block (findings, acknowledgments used); exits 0
    on pass, 1 on fail. No attestation: this is not a submission.
    """
    ctx = node_context(args, settings, prefix="opn-hazards-")
    verdict = pipeline.run_steps(ctx, steps=[ToolchainStep(), StatementStep(), HazardsStep()])
    summary = verdict.as_dict(settings.diagnostic_max_bytes)
    summary["hazards"] = ctx.data.get("hazards")
    sys.stdout.write(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    return EXIT_PASS if verdict.ok else EXIT_FAIL


def run_products(args: argparse.Namespace, settings: config.Settings) -> int:
    """F03: regenerate frontier.json, info.json, targets/index.json and every graph.json.

    Renders the checkout as it is, stamped with ``--commit`` (its committer time feeds
    ``ready_since``, R8). A defective graph (cycle, missing dep, ambiguous root) writes nothing
    and exits 1 with the problem named (R3). Library tags on a Mathlib-pinned graph need a scan
    inside the sandbox, which F10 wires; until then such a graph is refused here.
    """
    graph, commit = _checkout_and_commit(args.graph, args.commit)
    out_dir = args.out.resolve() if args.out is not None else graph
    claims_note = postmerge.refresh_claims(graph, getattr(args, "claims_url", None))
    scanner = library_scanner(graph, out_dir if args.out is not None else None, args, settings)
    try:
        products_ = products.generate(
            graph,
            rendered_from=commit,
            commit_time=graphmod.commit_timestamp(graph, commit),
            scanner=scanner,
        )
    except (graphmod.GraphError, schemas.SchemaError) as exc:
        sys.stdout.write(json.dumps({"ok": False, "error": str(exc)}) + "\n")
        sys.stderr.write(f"opn-gate: products not written: {exc}\n")
        return EXIT_FAIL
    written = products_.write(out_dir, write_meta=not args.no_meta and out_dir == graph)
    summary: dict[str, Any] = {
        "ok": True,
        "rendered_from": commit,
        "claims": claims_note or "refreshed",
        "written": [p.as_posix() for p in written],
        "files": sorted(p.as_posix() for p in products_.files),
    }
    sys.stdout.write(json.dumps(summary, indent=2) + "\n")
    return EXIT_PASS


def run_cache(args: argparse.Namespace, settings: config.Settings) -> int:
    return (
        run_cache_fetch(args)
        if args.cache_command == "fetch"
        else run_cache_publish(args, settings)
    )


def _spec_for(graph: Path, target_id: str) -> dict[str, Any]:
    spec_path = layout.gate_spec_path(graph, target_id)
    try:
        return schemas.load_json(spec_path, "gate-spec/v1")
    except schemas.SchemaError as exc:
        msg = f"cannot load {spec_path}: {exc}"
        raise CliError(msg) from exc


def run_cache_fetch(args: argparse.Namespace) -> int:
    """F10-R7 for the devcontainer and anyone else: fetch, verify, report. Exit 0 on a hit,
    1 otherwise — a miss is an answer, not an error."""
    graph = args.graph.resolve()
    if not graph.is_dir():
        msg = f"graph checkout not found: {graph}"
        raise CliError(msg)
    target_id = args.target or infer_target(graph)
    spec = _spec_for(graph, target_id)
    commit = args.commit
    if _git(graph, "rev-parse", "--is-inside-work-tree").returncode == 0:
        resolved = _git(graph, "rev-parse", "--verify", f"{commit}^{{commit}}").stdout.strip()
        commit = resolved or commit
    out_dir = _out_dir(args.out, "opn-cache-")
    result = cache.prepare(spec, graph, commit, out_dir / "olean-cache")
    doc = result.as_dict()
    doc["target"] = target_id
    doc["directory"] = str(out_dir / "olean-cache") if result.fetched else None
    sys.stdout.write(json.dumps(doc, indent=2) + "\n")
    return EXIT_PASS if result.status == "hit" else EXIT_FAIL


def run_cache_publish(args: argparse.Namespace, settings: config.Settings) -> int:
    """F10-R7, R8: the post-merge job's half — build every proved node's oleans from the merged
    tree (inside the image with ``--sandbox``, as the gate builds), pack them with a SHA-256
    manifest, and upload keyed by the merge commit. Without ``--bucket`` it stops after packing,
    which is how a laptop checks what a run would upload."""
    graph, commit = _checkout_and_commit(args.graph, args.commit)
    out_dir = _out_dir(args.out, "opn-cache-publish-")
    tree = export_tree(graph, commit, out_dir / "tree")
    target_id = args.target or infer_target(tree)
    spec = _spec_for(tree, target_id)
    workdir = out_dir / "work"
    tc: toolchain.Toolchain
    if args.sandbox:
        tag = args.image or ensure_image(spec, build=not args.no_build)
        tc = sandbox.SandboxToolchain(tag, sandbox.Caps.from_spec(spec), read_write=[workdir])
    else:
        try:
            tc = toolchain.LocalToolchain.from_settings(settings)
        except toolchain.ToolchainMissingError as exc:
            raise CliError(str(exc)) from exc
    try:
        built = cache.build(
            tree, target_id, tc, workdir, spec=spec, install=bool(args.install) and not args.sandbox
        )
        manifest, archive = cache.pack(built, graph_commit=commit, target_id=target_id, spec=spec)
    except (cache.CacheError, graphmod.GraphError, toolchain.ToolchainMissingError) as exc:
        sys.stdout.write(json.dumps({"ok": False, "error": str(exc)}) + "\n")
        sys.stderr.write(f"opn-gate: cache not published: {exc}\n")
        return EXIT_FAIL
    (out_dir / cache.MANIFEST).write_bytes(manifest)
    (out_dir / cache.ARCHIVE).write_bytes(archive)
    doc: dict[str, Any] = {
        "ok": True,
        "target": target_id,
        "commit": commit,
        "modules": sorted(built.modules),
        "archive_bytes": len(archive),
        "archive_sha256": cache.sha256(archive),
        "manifest": str(out_dir / cache.MANIFEST),
        "uploaded": False,
    }
    if args.bucket:
        try:
            store = objectstore.S3Store(args.bucket, prefix=args.prefix)
            cache.upload(store, target_id, commit, manifest, archive)
        except objectstore.ObjectStoreError as exc:
            doc["ok"] = False
            doc["error"] = str(exc)
            sys.stdout.write(json.dumps(doc, indent=2) + "\n")
            sys.stderr.write(f"opn-gate: cache built but not uploaded: {exc}\n")
            return EXIT_FAIL
        doc["uploaded"] = True
        doc["keys"] = [cache.archive_key(target_id, commit), cache.manifest_key(target_id, commit)]
    sys.stdout.write(json.dumps(doc, indent=2) + "\n")
    return EXIT_PASS


def run_sign(args: argparse.Namespace, settings: config.Settings) -> int:
    """Sign with the gate key read through config (C8); verify against the committed public key."""
    if not settings.gate_signing_key:
        msg = "OPN_GATE_SIGNING_KEY is not set"
        raise CliError(msg)
    doc = schemas.load_json(args.attestation)
    # F28-T9: a closure record is signed the same way, in the same step (C8: one reader); so
    # is an import attestation (F35-R4).
    signable = (*attestation.ACCEPTED_SCHEMAS, closure.SCHEMA, import_build.SCHEMA)
    if doc.get("schema") not in signable:
        msg = (
            "not an attestation, a closure record or an import attestation: "
            f"schema {doc.get('schema')!r}"
        )
        raise CliError(msg)
    public_key = args.public_key.read_text(encoding="utf-8")
    s = signer.SshKeygenSigner()
    with tempfile.TemporaryDirectory(prefix="opn-gate-key-") as tmp:
        key_path = Path(tmp) / "gate"
        key_path.touch(mode=0o600)
        key_path.write_text(settings.gate_signing_key.rstrip("\n") + "\n", encoding="utf-8")
        signed = postmerge.sign_gate(doc, key_path=key_path, signer=s)
    if not postmerge.verify(signed, public_key, s):
        msg = f"signature does not verify against {args.public_key}; wrong key?"
        raise CliError(msg)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(schemas.canonical_json(signed))
    sys.stdout.write(json.dumps({"signed": str(args.out), "key_id": signed["signature"]["key_id"]}))
    sys.stdout.write("\n")
    return EXIT_PASS


def _import_seam(
    args: argparse.Namespace,
    settings: config.Settings,
    spec: dict[str, Any],
    caps: sandbox.Caps,
) -> tuple[import_build.ImportSeam, str | None]:
    """The seam ``import-build`` runs on and the image it is, if any: the step-3 image under the
    job's own caps with ``--sandbox`` (every call narrows its mounts), else the local toolchain.
    Tests replace this."""
    if args.sandbox:
        tag = args.image or ensure_image(spec, build=not args.no_build)
        return sandbox.SandboxToolchain(tag, caps), tag
    try:
        return toolchain.LocalToolchain.from_settings(settings), None
    except toolchain.ToolchainMissingError as exc:
        raise CliError(str(exc)) from exc


def run_import_build(args: argparse.Namespace, settings: config.Settings) -> int:
    """F35-R4, R5: build every module of one import at the target's pin, replay each through the
    kernel, refuse a sorry or a foreign axiom under an entry theorem, and write the unsigned
    ``attestation.json`` and ``declarations.json`` beside the record; the oleans are packed under
    the work directory and, with ``--bucket``, uploaded. Contributor Lean: ``--sandbox`` on the
    job (C9). Exit 0 on a pass, 1 with the refusal named."""
    if args.upload is not None:
        return _import_upload(args)
    graph, commit = _checkout_and_commit(args.graph, args.commit)
    spec = _spec_for(graph, args.target)
    directory = import_build.import_dir(graph, args.target, args.name)
    if not (directory / import_build.RECORD_FILE).is_file():
        msg = f"no import record at {directory / import_build.RECORD_FILE}"
        raise CliError(msg)
    caps = sandbox.Caps(cpu=args.cpu, memory_mib=args.memory_mib, wallclock_s=args.wallclock_s)
    out_dir = _out_dir(args.out, "opn-import-build-")
    seam, image = _import_seam(args, settings, spec, caps)
    report: dict[str, Any] = {
        "target": args.target,
        "import": args.name,
        "graph_commit": commit,
        "sandboxed": bool(args.sandbox),
        "caps": {"cpu": caps.cpu, "memory_mib": caps.memory_mib, "wallclock_s": caps.wallclock_s},
    }
    try:
        outcome = import_build.run(
            graph,
            args.target,
            args.name,
            seam,
            out_dir / "work",
            spec=spec,
            graph_commit=commit,
            runner=settings.runner,
            caps=caps,
            image=image,
            install=bool(args.install) and not args.sandbox,
        )
    except import_build.ImportBuildError as exc:
        report.update(ok=False, refused=exc.diagnostic.as_dict(settings.diagnostic_max_bytes))
        sys.stdout.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
        sys.stderr.write(f"opn-gate: import not attested: {exc.diagnostic.message}\n")
        return EXIT_FAIL
    except toolchain.ToolchainMissingError as exc:
        raise CliError(str(exc)) from exc
    doc = outcome.attestation
    import_build.save_packed(out_dir / "cache", outcome.manifest, outcome.archives)
    (out_dir / import_build.ATTESTATION_FILE).write_bytes(schemas.canonical_json(doc))
    written: list[Path] = [] if args.no_write else import_build.write(graph, outcome)
    report.update(
        ok=True,
        tree_sha256=doc["tree_sha256"],
        modules=len(doc["modules"]),
        entry_theorems=doc["entry_theorems"],
        declarations=len(outcome.declarations["declarations"]),
        statements_unprinted=outcome.unprinted,
        wall_s=doc["wall_s"],
        peak_memory_mib=doc["peak_memory_mib"],
        peak_memory_source=outcome.peak_memory_source,
        image_digest=doc["image_digest"],
        written=[p.relative_to(graph).as_posix() for p in written],
        cache={
            "directory": str(out_dir / "cache"),
            "prefix": outcome.cache_prefix,
            "archives": sorted(outcome.archives),
            "bytes": sum(len(a) for a in outcome.archives.values()),
            "uploaded": False,
        },
    )
    if args.bucket:
        try:
            store = objectstore.S3Store(args.bucket, prefix=args.prefix)
            keys = import_build.upload(
                store, outcome.cache_prefix, outcome.manifest, outcome.archives
            )
        except objectstore.ObjectStoreError as exc:
            report["ok"] = False
            report["error"] = str(exc)
            sys.stdout.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
            sys.stderr.write(f"opn-gate: import attested but its oleans not uploaded: {exc}\n")
            return EXIT_FAIL
        report["cache"].update(uploaded=True, keys=keys)
    sys.stdout.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    return EXIT_PASS


def _import_upload(args: argparse.Namespace) -> int:
    """``import-build --upload DIR --bucket B``: the upload alone, from what an earlier run packed
    and held to its own manifest first. The workflow runs it in a step of its own, so the step
    that builds contributor Lean is granted nothing (C8)."""
    if not args.bucket:
        msg = "--upload needs --bucket"
        raise CliError(msg)
    try:
        manifest, raw, archives = import_build.load_packed(args.upload.resolve())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        msg = f"cannot read the packed cache under {args.upload}: {exc}"
        raise CliError(msg) from exc
    if manifest.get("target") != args.target or manifest.get("import") != args.name:
        msg = (
            f"the packed cache is of {manifest.get('target')}/{manifest.get('import')}, "
            f"not {args.target}/{args.name}"
        )
        raise CliError(msg)
    prefix = import_build.cache_prefix(manifest)
    try:
        store = objectstore.S3Store(args.bucket, prefix=args.prefix)
        keys = import_build.upload(store, prefix, raw, archives)
    except objectstore.ObjectStoreError as exc:
        sys.stdout.write(json.dumps({"ok": False, "error": str(exc)}) + "\n")
        sys.stderr.write(f"opn-gate: import oleans not uploaded: {exc}\n")
        return EXIT_FAIL
    sys.stdout.write(json.dumps({"ok": True, "uploaded": True, "keys": keys}, indent=2) + "\n")
    return EXIT_PASS


# --- the curator's commands (F08-R9 to R12) ------------------------------------------------------


def _graph_and_target(args: argparse.Namespace) -> tuple[Path, str]:
    """The checkout and the target every curator command works on, both checked to exist."""
    graph: Path = args.graph.resolve()
    if not graph.is_dir():
        msg = f"graph checkout not found: {graph}"
        raise CliError(msg)
    target_id = args.target or infer_target(graph)
    if not layout.graph_nodes_dir(graph, target_id).is_dir():
        msg = f"target {target_id!r} has no nodes directory in {graph}"
        raise CliError(msg)
    return graph, target_id


def _curator_common(args: argparse.Namespace) -> tuple[Path, str, str]:
    graph, target_id = _graph_and_target(args)
    date = args.date or attestation.utc_now().strftime(DATE_FORMAT)
    try:  # a malformed flag is a usage error, not a schema refusal after the work
        datetime.strptime(date, DATE_FORMAT).replace(tzinfo=UTC)
    except ValueError:
        msg = f"--date must be a UTC timestamp like 2026-09-10T12:13:14Z, got {date!r}"
        raise CliError(msg) from None
    return graph, target_id, date


def _curator_branch(graph: Path, branch: str, message: str, written: Sequence[str]) -> None:
    """A branch and one commit holding what a command wrote — the curator's pull request is
    then `git push` and `gh pr create`, under the curator's own credentials, which the gate
    never holds (C8; F08-Q17)."""
    if _git(graph, "rev-parse", "--is-inside-work-tree").returncode != 0:
        msg = f"--branch needs a git checkout; {graph} is not one"
        raise CliError(msg)
    for step in (
        ["checkout", "-q", "-b", branch],
        ["add", "--", *written],
        ["commit", "-q", "-m", message],
    ):
        proc = _git(graph, *step)
        if proc.returncode != 0:
            msg = f"git {step[0]} failed: {proc.stderr.strip()}"
            raise CliError(msg)


def _emit_curator(doc: dict[str, Any], graph: Path, branch: str | None, message: str) -> int:
    if branch:
        _curator_branch(graph, branch, message, [str(p) for p in doc.get("written", [])])
        doc["branch"] = branch
        doc["next"] = f"git push -u origin {branch} && gh pr create --fill"
    sys.stdout.write(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
    return EXIT_PASS


def run_revise(args: argparse.Namespace, settings: config.Settings) -> int:
    graph, target_id, date = _curator_common(args)
    statement = _read_flag_file(args.statement, "--statement")
    witness = _read_flag_file(args.witness, "--witness") if args.witness is not None else None
    relation_proof = (
        _read_flag_file(args.relation_proof, "--relation-proof")
        if args.relation_proof is not None
        else None
    )
    if not args.request.is_file():
        msg = f"--request {args.request} is not a file"
        raise CliError(msg)
    revision = curator.revise(
        graph,
        target_id,
        args.node_id,
        statement,
        args.request,
        author=args.author,
        date=date,
        witness=witness,
        relation=args.relation,
        relation_proof=relation_proof,
    )
    doc = {"ok": True, **revision.as_dict()}
    return _emit_curator(doc, graph, args.branch, f"revise: {args.node_id} -> {revision.new_id}")


def run_consolidate(args: argparse.Namespace, settings: config.Settings) -> int:
    graph, target_id, date = _curator_common(args)
    defeq: curator.Defeq | None = None
    if not args.no_toolchain:
        spec_path = layout.gate_spec_path(graph, target_id)
        try:
            spec = schemas.load_json(spec_path, "gate-spec/v1")
        except schemas.SchemaError as exc:
            msg = f"cannot load {spec_path}: {exc}"
            raise CliError(msg) from exc
        out_dir = _out_dir(args.out, "opn-consolidate-")
        workdir = out_dir / "work"
        tc: toolchain.Toolchain
        if args.sandbox:
            tag = args.image or ensure_image(spec, build=not args.no_build)
            tc = sandbox.SandboxToolchain(tag, sandbox.Caps.from_spec(spec), read_write=[workdir])
        else:
            try:
                tc = toolchain.LocalToolchain.from_settings(settings)
            except toolchain.ToolchainMissingError as exc:
                raise CliError(str(exc)) from exc
        ctx = RunContext(
            graph_root=graph,
            claim=Claim(target_id, args.keep),
            spec=spec,
            gate_spec_hash=schemas.content_hash(spec_path.read_bytes()),
            changes=None,
            workdir=workdir,
            toolchain=tc,
            settings=settings,
            install_toolchain=bool(args.install) and not args.sandbox,
        )

        def defeq(kept: layout.Node, dropped: layout.Node) -> bool:
            return curator.statements_defeq(ctx, kept, dropped)

    record = curator.consolidate(
        graph, target_id, args.keep, args.drop, author=args.author, date=date, defeq=defeq
    )
    written = [record.resolve().relative_to(graph).as_posix()]
    doc = {"ok": True, "keep": args.keep, "drop": args.drop, "written": written}
    return _emit_curator(doc, graph, args.branch, f"consolidate: {args.drop} into {args.keep}")


def run_status(args: argparse.Namespace, settings: config.Settings) -> int:
    graph, target_id, date = _curator_common(args)
    # D-33 (a) is judged at the declaration's own date, which is what the record carries; a date
    # after the clock is refused, since it could open N days early and would outrank every later
    # record (F03-Q5: the latest record wins).
    clock = attestation.utc_now()
    now = datetime.strptime(date, DATE_FORMAT).replace(tzinfo=UTC)
    if now > clock:
        msg = (
            f"--date {date} is after the clock ({clock.strftime(DATE_FORMAT)}); "
            "a declaration is not dated in the future"
        )
        raise CliError(msg)
    record = curator.declare_status(
        graph,
        target_id,
        args.ref,
        args.status,
        args.cause,
        author=args.author,
        date=date,
        now=now,
        last_merge=last_progress_merge(graph, target_id),
        k=args.k,
        n_days=args.n,
        reference=args.reference,
    )
    written = [record.resolve().relative_to(graph).as_posix()]
    doc = {"ok": True, "ref": args.ref, "status": args.status, "written": written}
    return _emit_curator(doc, graph, args.branch, f"status: {args.ref} {args.status}")


def run_shelve(args: argparse.Namespace, settings: config.Settings) -> int:
    """F31-R9: ``shelve <node> --cause … [--route F] [--unshelve] --key K`` writes one
    SSH-signed ``shelving/v1`` record; the refusals are ``curator.shelve``'s."""
    graph, target_id, date = _curator_common(args)
    action = "unshelved" if args.unshelve else "shelved"
    record = curator.shelve(
        graph,
        target_id,
        args.node_id,
        action=action,
        route=args.route,
        cause=args.cause,
        author=args.author,
        date=date,
        key_path=args.key.resolve(),
        signer=signed.default_signer(),
    )
    written = [record.resolve().relative_to(graph.resolve()).as_posix()]
    doc = {
        "ok": True,
        "node": args.node_id,
        "action": action,
        "scope": "route" if args.route else "node",
        "route": args.route,
        "written": written,
    }
    return _emit_curator(doc, graph, args.branch, f"shelve: {args.node_id} {action}")


# --- intake and fidelity (F11-R2, R3, R5) ----------------------------------------------------


def _intake_graph(args: argparse.Namespace) -> Path:
    """The checkout an intake command works on. Unlike the curator's commands this cannot ask
    for the target's nodes directory: ``intake new`` is what creates it."""
    graph: Path = args.graph.resolve()
    if not graph.is_dir():
        msg = f"graph checkout not found: {graph}"
        raise CliError(msg)
    return graph


def _intake_date(args: argparse.Namespace) -> str:
    date = args.date or attestation.utc_now().strftime(DATE_FORMAT)
    try:
        datetime.strptime(date, DATE_FORMAT).replace(tzinfo=UTC)
    except ValueError:
        msg = f"--date must be a UTC timestamp like 2026-09-10T12:13:14Z, got {date!r}"
        raise CliError(msg) from None
    return date


#: The gate-spec fields that belong to one target rather than to the graph's trust base: its id,
#: its Mathlib pin, and the image digest that carries that pin's oleans (F11-R6).
PER_TARGET_SPEC_FIELDS: tuple[str, ...] = ("graph_id", "mathlib_sha", "devcontainer_ref")


def spec_template(graph: Path, given: Path | None, mathlib_sha: str | None) -> dict[str, Any]:
    """R2: the gate settings the new target inherits.

    Inherited rather than invented, and inherited from the *graph* rather than from this repo:
    the axiom allowlist, the hazard checkers and the step-3 caps are what the graph's own gate
    runs under (D-35), and a target quietly listed under a different allowlist would be a second
    trust base. With no single answer in the graph the curator has to say which one.

    The image is not trust base: R6 makes it a function of the Mathlib pin. So every target must
    agree on the rest, and the image comes from the targets pinned to the new record's Mathlib —
    none of them, and no target in the graph can supply an image with its oleans.
    """
    if given is not None:
        return schemas.load_json(given.resolve(), "gate-spec/v1")
    existing = (
        sorted(p for p in (graph / "targets").glob("*/gate-spec.json") if p.is_file())
        if (graph / "targets").is_dir()
        else []
    )
    if not existing:
        msg = "this graph has no target to inherit gate settings from; pass --spec"
        raise CliError(msg)
    specs = [schemas.load_json(p, "gate-spec/v1") for p in existing]

    def trust_base(spec: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in spec.items() if k not in PER_TARGET_SPEC_FIELDS}

    if any(trust_base(spec) != trust_base(specs[0]) for spec in specs[1:]):
        msg = "this graph's targets do not agree on one gate-spec; pass --spec"
        raise CliError(msg)
    sharing = [spec for spec in specs if spec.get("mathlib_sha") == mathlib_sha]
    if not sharing:
        msg = (
            f"no target in this graph is pinned to Mathlib {mathlib_sha}, so none names an image "
            "carrying its oleans (F11-R6); pass --spec"
        )
        raise CliError(msg)
    if len({spec.get("devcontainer_ref") for spec in sharing}) != 1:
        msg = f"the targets pinned to Mathlib {mathlib_sha} name different images; pass --spec"
        raise CliError(msg)
    return sharing[0]


def intake_checker(
    graph: Path, target_id: str, args: argparse.Namespace, settings: config.Settings
) -> intake.Checker:
    """R2's admission seam, wired to the real thing: F08's admission for the root node, and a
    plain elaboration for each definition, which is all a ``defs/`` file can be asked.

    Both run wherever the caller says — ``--sandbox`` puts them in the step-3 image, which is
    where the authoritative gate will run them (C9).
    """
    spec_path = layout.gate_spec_path(graph, target_id)
    out_dir = _out_dir(getattr(args, "out", None), "opn-intake-")

    def check(path: Path, subject: str) -> intake.SubjectCheck:
        spec = schemas.load_json(spec_path, "gate-spec/v1")
        workdir = out_dir / subject / "work"
        workdir.mkdir(parents=True, exist_ok=True)
        tc: toolchain.Toolchain
        if args.sandbox:
            tag = args.image or ensure_image(spec, build=not args.no_build)
            tc = sandbox.SandboxToolchain(
                tag, sandbox.Caps.from_spec(spec), read_only=[path], read_write=[workdir]
            )
        else:
            try:
                tc = toolchain.LocalToolchain.from_settings(settings)
            except toolchain.ToolchainMissingError as exc:
                raise CliError(str(exc)) from exc
        ctx = RunContext(
            graph_root=graph,
            claim=Claim(target_id, path.name if path.is_dir() else subject),
            spec=spec,
            gate_spec_hash=schemas.content_hash(spec_path.read_bytes()),
            changes=None,
            workdir=workdir,
            toolchain=tc,
            settings=settings,
            install_toolchain=bool(args.install) and not args.sandbox,
        )
        if subject == fidelity.ROOT_SUBJECT or path.is_dir():
            # The root, or (F35-R7) a further node of an imported target: a node directory is
            # admitted as a node; only a defs/ file is merely elaborated.
            result = admit.run(ctx)
            detail = "" if result.admitted else f"{result.first_failing_check}: {result.diagnostic}"
            return intake.SubjectCheck(subject, result.admitted, detail)
        return _elaborate_definition(ctx, path, subject)

    return check


def _elaborate_definition(ctx: RunContext, path: Path, subject: str) -> intake.SubjectCheck:
    """A definition is not a node, so F08's admission does not apply to it; what does is that it
    elaborates at all — with the definitions it imports built first, in their order, which is
    ``opn_gate.defs``'s job everywhere a Context is compiled (F11-R2; F01-Q2)."""
    resolved = ToolchainStep().run(ctx)
    if not resolved.ok:
        return intake.SubjectCheck(subject, False, "the pinned toolchain is not available")
    tc: toolchain.ResolvedToolchain = ctx.data["toolchain"]
    target_dir = layout.gate_spec_path(ctx.graph_root, ctx.claim.target_id).parent
    problem = defs.compile_all(
        ctx.toolchain, tc, target_dir, ctx.workdir, timeout_s=ctx.wallclock_s
    )
    if problem is None:
        return intake.SubjectCheck(subject, True)
    if problem.details.get("file") == path.name or problem.code in ("defs-cycle", "timeout"):
        messages = problem.details.get("messages") or []
        texts = [str(m.get("text", "")) for m in messages if isinstance(m, dict)][:3]
        return intake.SubjectCheck(subject, False, "; ".join(texts) or problem.message)
    # Another definition failed first; this one is judged once that one is fixed (C7: named).
    return intake.SubjectCheck(subject, False, f"blocked by {problem.message}")


def run_intake(args: argparse.Namespace, settings: config.Settings) -> int:
    graph = _intake_graph(args)
    if args.action == "post":
        written = intake.post(
            graph, args.target_id, venue=args.venue, url=args.url, date=_intake_date(args)
        )
        doc: dict[str, Any] = {"ok": True, "target": args.target_id, "written": list(written)}
        return _emit_curator(doc, graph, args.branch, f"intake: {args.target_id} posted")
    if args.action == "activate":
        written = intake.activate(
            graph, args.target_id, author=args.author, date=_intake_date(args)
        )
        doc = {"ok": True, "target": args.target_id, "written": list(written)}
        return _emit_curator(doc, graph, args.branch, f"intake: {args.target_id} active")
    if args.action == "import-fc":
        return run_import_fc(args, settings, graph)
    if args.action == "import-proof":
        return run_import_proof(args, settings, graph)
    if args.action == "import-proof-file":
        proof_file = intake.import_proof_file(
            graph,
            args.target_id,
            args.node,
            theorem=args.theorem,
            term=args.term,
            modules=args.module or (),
        )
        return _emit_curator(
            {"ok": True, **proof_file.as_dict()},
            graph,
            args.branch,
            f"prove {args.node} by {args.theorem} of an imported development",
        )
    record = intake.with_classification(
        intake.read_record(args.record.resolve()),
        arxiv=args.arxiv or (),
        msc=args.msc or (),
    )  # F25-R4: refused by name before anything is written
    checker: intake.Checker = (
        _fake_checker
        if args.no_toolchain
        else intake_checker(graph, args.target_id, args, settings)
    )
    result = intake.new(
        graph,
        args.target_id,
        doc=record,
        root_dir=args.root.resolve(),
        defs_dir=args.defs.resolve() if args.defs else None,
        spec_template=spec_template(graph, args.spec, record["library_coverage"]["mathlib_sha"]),
        checker=checker,
        author=args.author,
        date=_intake_date(args),
        repo_url=settings.graph_repo_url,  # F15-R13: a proposal's ref is an issue there
    )
    return _emit_curator(
        {"ok": True, **result.as_dict()}, graph, args.branch, f"intake: list {args.target_id}"
    )


def _fake_checker(path: Path, subject: str) -> intake.SubjectCheck:
    return intake.SubjectCheck(subject, True, "admission skipped (--no-toolchain)")


def run_import_fc(args: argparse.Namespace, settings: config.Settings, graph: Path) -> int:
    """R9: one Formal Conjectures statement, copied in under its own licence.

    The curator's half of the record comes in as a file (`--from`): prior art, domains, the title
    and the paraphrase are what only a person can write. The upstream half — provenance, sources
    and the track — is derived from the import, so a copied target cannot describe itself as
    anything but a copy.
    """
    base = intake.read_record(args.record.resolve())
    checker: intake.Checker = (
        _fake_checker
        if args.no_toolchain
        else intake_checker(graph, args.target_id, args, settings)
    )
    result = intake.import_fc(
        graph,
        args.target_id,
        source=args.source.resolve(),
        rel_path=args.rel_path,
        commit=args.commit,
        base=base,
        witness=_read_flag_file(args.witness, "--witness"),
        statement=(_read_flag_file(args.statement, "--statement") if args.statement else None),
        defs_dir=args.defs.resolve() if args.defs else None,
        acknowledged_hazards=_acknowledged_hazards(args.hazards),
        repo=args.repo,
        url=args.url,
        licence=args.licence,
        attribution=args.attribution,
        upstream_author=args.upstream_author,
        spec_template=spec_template(graph, args.spec, base["library_coverage"]["mathlib_sha"]),
        checker=checker,
        author=args.author,
        date=_intake_date(args),
        listed_max=settings.listed_targets_max,
        evidence_catalog=_evidence_catalog(args.evidence_from),
        evidence_key=args.key,
        network_commit=args.network_commit,
    )
    doc: dict[str, Any] = {"ok": True, **result.as_dict()}
    doc["written"] = [*doc.get("written", []), *result.evidence]
    return _emit_curator(doc, graph, args.branch, f"intake: import {args.target_id}")


RELATION_LABEL_FILE = "relation"
HAZARDS_FILE = "hazards.yaml"


def _node_spec(directory: Path) -> intake.NodeSpec:
    """`--node DIR` of ``intake import-proof``: a further node, read from a directory named for
    its id that holds ``Statement.lean``, ``Witness.lean``, and what says its relation to the
    root (D-30): a ``Relation.lean`` carrying its own ``-- relation: <label>`` line (F03's
    convention: the file carries its claim), or with no such file a one-word ``relation`` file,
    or nothing, which is ``related``. ``hazards.yaml`` holds its step-6 acknowledgements."""
    if not directory.is_dir():
        msg = f"--node {directory} is not a directory"
        raise CliError(msg)
    relation_file = directory / scaffold.RELATION_FILE
    proof = _read_flag_file(relation_file, "--node") if relation_file.is_file() else None
    label_file = directory / RELATION_LABEL_FILE
    label = "related"
    if proof is not None:
        found = graphmod.relation_of(directory, "variant")
        if found is None:
            msg = (
                f"{relation_file} carries no `-- relation: <label>` line, so it claims nothing "
                "(D-30; F08-Q6)"
            )
            raise intake.IntakeError(msg)
        label = found
    elif label_file.is_file():
        label = label_file.read_text(encoding="utf-8").strip()
    hazards = _acknowledged_hazards(
        directory / HAZARDS_FILE if (directory / HAZARDS_FILE).is_file() else None
    )
    return intake.NodeSpec(
        node_id=directory.name,
        statement=_read_flag_file(directory / "Statement.lean", "--node"),
        witness=_read_flag_file(directory / "Witness.lean", "--node"),
        relation=label,
        relation_proof=proof,
        acknowledged_hazards=tuple(hazards or ()),
    )


def run_import_proof(args: argparse.Namespace, settings: config.Settings, graph: Path) -> int:
    """F35-R7 (D-6, D-38 v3.53): stage the intake of a target whose proof exists in Lean
    elsewhere, and print the pull requests that put the rest of it on the record, in order.

    The root's statement, witness, definitions and acknowledgements are taken as ``intake
    import-fc`` takes them and go through ``intake.new`` unchanged; the record is marked
    ``origin: imported``; each ``--import`` is the directory an import is staged in, read and
    held to its own mode's checks before anything is written; each ``--node`` is a further node
    with its relation to the root, admitted here and staged beside the graph for its own
    proposal. Nothing of the import and no proof rides the intake."""
    record = intake.with_classification(
        intake.read_record(args.record.resolve()),
        arxiv=args.arxiv or (),
        msc=args.msc or (),
    )
    checker: intake.Checker = (
        _fake_checker
        if args.no_toolchain
        else intake_checker(graph, args.target_id, args, settings)
    )
    result = intake.import_proof(
        graph,
        args.target_id,
        doc=record,
        statement=_read_flag_file(args.statement, "--statement"),
        witness=_read_flag_file(args.witness, "--witness"),
        import_dirs=[p.resolve() for p in args.imports],
        root_id=args.root_id,
        defs_dir=args.defs.resolve() if args.defs else None,
        acknowledged_hazards=_acknowledged_hazards(args.hazards),
        nodes=[_node_spec(p.resolve()) for p in args.nodes or ()],
        spec_template=spec_template(graph, args.spec, record["library_coverage"]["mathlib_sha"]),
        memory_mib=args.memory_mib,
        checker=checker,
        author=args.author,
        date=_intake_date(args),
        repo_url=settings.graph_repo_url,
        staging=args.staging.resolve() if args.staging else None,
    )
    return _emit_curator(
        {"ok": True, **result.as_dict()},
        graph,
        args.branch,
        f"intake: list {args.target_id} (imported)",
    )


def _acknowledged_hazards(path: Path | None) -> list[dict[str, Any]] | None:
    """`--hazards FILE`: a YAML list of {checker, location, justification} (F14-T18)."""
    if path is None:
        return None
    if not path.is_file():
        msg = f"--hazards {path} is not a file"
        raise CliError(msg)
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, list):
        msg = f"--hazards {path}: expected a YAML list of acknowledgements"
        raise CliError(msg)
    return [dict(item) for item in loaded]


def _evidence_catalog(path: Path | None) -> dict[str, Any] | None:
    """F14-R4: the catalog named by ``--evidence-from``, or ``None``; an unreadable one is a
    refusal, like every other curator input."""
    if path is None:
        return None
    from opn_gate import evidence as evidencemod  # noqa: PLC0415 — only the evidence acts need it

    try:
        return evidencemod.load_catalog(path.resolve())
    except evidencemod.EvidenceError as exc:
        raise intake.IntakeError(str(exc)) from exc


def run_evidence(args: argparse.Namespace, settings: config.Settings) -> int:
    """F14-R4: record a curated target's catalog evidence and the attempts its row names, checked
    against the file the target was imported from."""
    del settings  # nothing configurable: the record is the catalog's row, pinned to the root
    from opn_gate import evidence as evidencemod  # noqa: PLC0415

    graph = _intake_graph(args)
    directory = intake.target_dir(graph, args.target_id)
    record = intake.load_doc(directory)
    if record is None:
        msg = (
            f"target {args.target_id!r} has no {intake.TARGET_FILE}; evidence is recorded for a "
            "curated target (F14-R4)"
        )
        raise intake.IntakeError(msg)
    upstream = (record.get("provenance") or {}).get("upstream_path")
    catalog = _evidence_catalog(args.catalog)
    assert catalog is not None  # --catalog is required
    try:
        written = evidencemod.add(
            directory,
            catalog,
            args.key,
            network_commit=args.network_commit,
            recorded_by=args.author,
            date=_intake_date(args),
            upstream_path=str(upstream) if upstream else None,
        )
    except evidencemod.EvidenceError as exc:
        raise intake.IntakeError(str(exc)) from exc
    root = graph.resolve()
    doc: dict[str, Any] = {
        "ok": True,
        "target": args.target_id,
        "key": args.key,
        "written": [p.resolve().relative_to(root).as_posix() for p in written],
    }
    return _emit_curator(doc, graph, args.branch, f"evidence: {args.target_id} {args.key}")


def run_source(args: argparse.Namespace, settings: config.Settings) -> int:
    """F35-R14: ``source fetch-arxiv <id>v<n>`` — download that version's e-print source, read
    the archive as untrusted data, and stage ``targets/<id>/sources/<sha256>/`` with its record
    for the curator's pull request. A refusal names its code and writes nothing; TeX is never
    run."""
    del settings  # nothing configurable: the listing and the archive are the inputs
    graph = _intake_graph(args)
    directory = intake.target_dir(graph, args.target)
    if not directory.is_dir():
        msg = f"target {args.target!r} is not in {graph}; a source is held under a target"
        raise CliError(msg)
    permission: dict[str, Any] | None = None
    if args.permission is not None:
        loaded = yaml.safe_load(_read_flag_file(args.permission, "--permission"))
        if not isinstance(loaded, dict):
            msg = f"--permission {args.permission} must hold one grant (a YAML mapping)"
            raise CliError(msg)
        permission = loaded
    try:
        got = source_fetch.fetch_arxiv(
            directory,
            args.identifier,
            target_id=args.target,
            curator=args.curator,
            date=_intake_date(args),
            licence=args.licence,
            permission=permission,
            main=args.main,
            title=args.title,
            authors=args.author,
            get=source_fetch.http_get,
        )
    except source_fetch.SourceError as exc:
        doc = {"ok": False, "code": exc.code, "refused": str(exc)}
        sys.stdout.write(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
        sys.stderr.write(f"opn-gate: refused: {exc}\n")
        return EXIT_FAIL
    root = graph.resolve()
    written = sorted(
        p.resolve().relative_to(root).as_posix() for p in got.directory.rglob("*") if p.is_file()
    )
    out: dict[str, Any] = {
        "ok": True,
        "target": args.target,
        "sha256": got.record["sha256"],
        "version": got.record["version"],
        "licence": got.record["licence"],
        "main": got.record["main"],
        "written": written,
        "skipped": got.skipped,
    }
    sys.stdout.write(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    return EXIT_PASS


def run_fidelity(args: argparse.Namespace, settings: config.Settings) -> int:
    """R3: append one certificate, and print the grade the target now derives from the set.

    F12-R9: a signature (``screened-and-signed`` and up) is refused unless the QA pass is
    complete for the statement as it stands with no unrouted finding, and every exhibit the
    grade rests on has been replayed through the toolchain seam (R15) — the certificate then
    cites those exhibits and the brief files, and nothing else (R2).
    """
    graph = _intake_graph(args)
    directory = intake.target_dir(graph, args.target_id)
    evidence = _read_flag_file(args.evidence, "--evidence")
    cited: dict[str, Any] = {"exhibits": (), "files": ()}

    def gate(subject: str, grade: str) -> None:
        def replay(rows: tuple[qa.Row, ...]) -> list[Diagnostic]:
            ctx = _qa_context(args, settings, graph, args.target_id)
            return qa.replay_exhibits(ctx, rows, timeout_s=settings.qa_attempt_budget_s)

        state = qa.grade_gate(directory, subject, replay=replay)
        cited["exhibits"], cited["files"] = qa.certificate_citations(state)

    if fidelity.is_signature(args.grade):
        gate(args.subject, args.grade)  # before the author rules, so the refusal is the useful one
    path = fidelity.attest(
        directory,
        args.subject,
        args.grade,
        attestor=args.by,
        subject_author=args.subject_author,
        date=_intake_date(args)[:10],
        evidence=evidence,
        evidence_files=tuple(cited["files"]),
        exhibits=tuple(cited["exhibits"]),
        gate=gate,
    )
    doc: dict[str, Any] = {
        "ok": True,
        "target": args.target_id,
        "subject": args.subject,
        "grade": args.grade,
        "target_grade": fidelity.target_grade(directory),
        "subjects": [row.as_dict() for row in fidelity.subject_grades(directory)],
        "written": [path.resolve().relative_to(graph.resolve()).as_posix()],
    }
    message = f"fidelity: {args.target_id} {args.subject} {args.grade}"
    return _emit_curator(doc, graph, args.branch, message)


# --- steward (F15-R1, R2) -------------------------------------------------------------------------


PUBLISHED_KEYS_URL = "https://github.com/{login}.keys"
KEYS_TIMEOUT_S = 10


def published_keys(login: str) -> list[str]:
    """The keys GitHub publishes for ``login`` — network, never run by the gate (F15-R2)."""
    import urllib.request  # noqa: PLC0415 — the one command that reaches the network

    if not steward.LOGIN_RE.match(login):
        msg = f"{login!r} is not a GitHub login"
        raise CliError(msg)
    request = urllib.request.Request(  # noqa: S310 — https, the login validated above
        PUBLISHED_KEYS_URL.format(login=login), headers={"User-Agent": "opn-gate"}
    )
    with urllib.request.urlopen(request, timeout=KEYS_TIMEOUT_S) as resp:  # noqa: S310
        text = resp.read().decode("utf-8", errors="replace")
    return [line.strip() for line in text.splitlines() if line.strip()]


def key_matches(record_key: str, published: list[str]) -> bool:
    """Whether the record's key is one the login publishes: the type and the key material,
    ignoring the comment either side may carry."""
    wanted = record_key.split()[:2]
    return any(line.split()[:2] == wanted for line in published)


def run_steward(args: argparse.Namespace, settings: config.Settings) -> int:
    """F15-R2: ``steward commit``, ``steward step-down`` and, for a curator, ``steward check``."""
    verifier = signed.default_signer()
    if args.action == "check":
        record = steward.read_record(args.record.resolve())
        doc: dict[str, Any] = {
            "ok": True,
            "record": args.record.name,
            "login": record.login,
            "action": record.action,
            "verifies": signed.verifies(record.doc, verifier),
            "sentence_fixed": record.commitment == steward.SENTENCE_FOR.get(record.action),
            "key_id": verifier.fingerprint(record.key),
            "published": None,
        }
        if args.keys_from is not None:
            keys = [
                line.strip()
                for line in _read_flag_file(args.keys_from, "--keys-from").splitlines()
                if line.strip()
            ]
            doc["published"] = key_matches(record.key, keys)
        elif not args.offline:
            try:
                doc["published"] = key_matches(record.key, published_keys(record.login))
            except OSError as exc:
                doc["published"] = None
                doc["fetch_error"] = f"{type(exc).__name__}: {exc}"
        doc["ok"] = bool(
            doc["verifies"] and doc["sentence_fixed"] and doc["published"] is not False
        )
        sys.stdout.write(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
        return EXIT_PASS if doc["ok"] else EXIT_FAIL
    graph = _intake_graph(args)
    directory = intake.target_dir(graph, args.target_id)
    date = _intake_date(args)
    path = steward.write(
        directory,
        action=steward.COMMIT if args.action == "commit" else steward.STEP_DOWN,
        login=args.login,
        name=str(getattr(args, "name", "") or ""),
        link=str(getattr(args, "link", "") or ""),
        date=date,
        key_path=args.key.resolve(),
        signer=verifier,
    )
    doc = {
        "ok": True,
        "target": args.target_id,
        "action": args.action,
        "login": args.login,
        "active": [s.as_dict() for s in steward.active(directory, verifier)],
        "written": [path.resolve().relative_to(graph.resolve()).as_posix()],
    }
    return _emit_curator(
        doc, graph, args.branch, f"steward: {args.login} {args.action} {args.target_id}"
    )


def run_explainer(args: argparse.Namespace, settings: config.Settings) -> int:
    """F15-R8: ``explainer sign`` — one signature file, signed with the signer's own key."""
    graph = _intake_graph(args)
    node_dir = layout.graph_nodes_dir(graph, args.target_id) / args.node_id
    if not node_dir.is_dir():
        msg = f"{args.target_id}/{args.node_id} is not a node of {graph}"
        raise CliError(msg)
    path = explainers.sign(
        node_dir,
        args.explainer,
        target_id=args.target_id,
        signer_login=args.by,
        date=_intake_date(args),
        key_path=args.key.resolve(),
        signer=signed.default_signer(),
        approves=args.sections,
    )
    doc = {
        "ok": True,
        "target": args.target_id,
        "node": args.node_id,
        "explainer": args.explainer,
        "signer": args.by,
        "sections": args.sections,
        "written": [path.resolve().relative_to(graph.resolve()).as_posix()],
    }
    message = f"explainer: {args.by} signed {args.explainer[:12]} on {args.node_id}"
    return _emit_curator(doc, graph, args.branch, message)


def run_review(args: argparse.Namespace, settings: config.Settings) -> int:
    """F26-R2: ``review open`` writes the background review of ``--target``, or of every target
    with a ``gate-spec.json`` under ``--all``, into the checkout: one JSON line per target naming
    what was written, or that a review exists, or why nothing could be (no root, no words). Exit 1
    when any target failed; nothing is committed or pushed — the curator commits what was
    written, directly, since a ``network`` opening is never admitted by pull request."""
    graph: Path = args.graph.resolve()
    if not graph.is_dir():
        msg = f"graph checkout not found: {graph}"
        raise CliError(msg)
    day = args.date or clock.today().isoformat()
    try:
        date.fromisoformat(day)
    except ValueError:
        msg = f"--date must be a day like 2026-10-12, got {day!r}"
        raise CliError(msg) from None
    if args.action == "run":
        return _review_run(args, settings, graph, day)
    targets = [args.target] if args.target else review_open.target_ids(graph)
    failed = False
    for target_id in targets:
        summary = review_open.open_review(graph, target_id, day=day)
        failed = failed or not summary["ok"]
        sys.stdout.write(json.dumps(summary, ensure_ascii=False) + "\n")
    return EXIT_FAIL if failed else EXIT_PASS


def _review_run(args: argparse.Namespace, settings: config.Settings, graph: Path, day: str) -> int:
    """F26-R13: ``review run`` — stages 3, 4 and 6 of one target's review, every check
    elaborated through the toolchain seam (in the step-3 image with ``--sandbox``), the records
    written into the checkout and nothing committed. One JSON summary on stdout; ``written`` is
    empty on a second run over the same records."""
    spec_path = layout.gate_spec_path(graph, args.target)
    try:
        spec = schemas.load_json(spec_path, "gate-spec/v1")
    except schemas.SchemaError as exc:
        msg = f"cannot load {spec_path}: {exc}"
        raise CliError(msg) from exc
    workdir = Path(tempfile.mkdtemp(prefix="opn-review-run-"))
    tc: toolchain.Toolchain
    if args.sandbox:
        tag = args.image or ensure_image(spec, build=not args.no_build)
        tc = sandbox.SandboxToolchain(tag, sandbox.Caps.from_spec(spec), read_write=[workdir])
    else:
        try:
            tc = toolchain.LocalToolchain.from_settings(settings)
        except toolchain.ToolchainMissingError as exc:
            raise CliError(str(exc)) from exc
    raw_sha = spec.get("mathlib_sha")
    try:
        resolved = tc.resolve(
            str(spec["lean_toolchain"]),
            install=False,
            mathlib_sha=str(raw_sha) if raw_sha else None,
        )
    except (toolchain.ToolchainMissingError, toolchain.ToolchainError) as exc:
        raise CliError(str(exc)) from exc
    runner = review_lean.Runner(
        tc, resolved, workdir, budget_s=settings.qa_attempt_budget_s, jobs=max(1, args.jobs)
    )
    opts = review_job.Settings(
        run_id=args.run, date=day, budget_s=settings.qa_attempt_budget_s, jobs=max(1, args.jobs)
    )
    summary = review_job.review_run(graph, args.target, runner, dict(spec), opts)
    summary["sandboxed"] = bool(args.sandbox)
    sys.stdout.write(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    return EXIT_PASS if summary.get("ok") else EXIT_FAIL


def run_gloss(args: argparse.Namespace, settings: config.Settings) -> int:
    """F20-R12: the steward's commands on glosses and explainers — ``revise`` writes the current
    version to an editable file, ``file`` checks an edited one as the gate would and places it
    under its hash, ``sign`` writes a gloss signature with the signer's own key. A refusal is
    ``{"ok": false, ...}`` and exit 1 with nothing left behind (C7)."""
    graph = _intake_graph(args)
    if args.action == "revise":
        return _gloss_revise(args, graph)
    if args.action == "file":
        return _gloss_file(args, graph, settings)
    if args.action == "coverage":
        return _gloss_coverage(graph)
    return _gloss_sign(args, graph)


def _gloss_coverage(graph: Path) -> int:
    """R20: the coverage report as JSON; exit 0 exactly when it is complete, 1 otherwise. The
    commit it was taken at is the checkout's HEAD, or null outside a git checkout."""
    doc = glosses.coverage(graph)
    top = _git(graph, "rev-parse", "--show-toplevel")
    head = _git(graph, "rev-parse", "--verify", "HEAD")
    own = top.returncode == 0 and Path(top.stdout.strip()).resolve() == graph.resolve()
    doc = {"commit": head.stdout.strip() if own and head.returncode == 0 else None, **doc}
    sys.stdout.write(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
    return EXIT_PASS if doc["complete"] else EXIT_FAIL


#: What ``gloss revise`` writes a new chain's body as: a prompt to the author, not prose.
#: F20-T16 (Q21): the placeholder states the gloss contract, math first.
_NEW_GLOSS_BODY = (
    "Open with the statement in LaTeX, displayed, every hypothesis and quantifier as the Lean "
    "has them; then any Lean convention that changes the meaning; prose last.\n"
)
_NEW_EXPLAINER_BODY = "## The idea\n\nSay what the proof does and why it works.\n"


def _gloss_subject(
    graph: Path, target_id: str, subject: str
) -> tuple[dict[str, Any], Path, str, list[glosses.Version]]:
    """``gloss revise``'s subject: the front matter fields that name it, the directory its
    versions sit in, that directory's name (``gloss`` or ``explainer``) and its versions."""
    target_dir = layout.graph_nodes_dir(graph, target_id).parent
    kind, _, rest = subject.partition(":")
    if not target_dir.is_dir():
        msg = f"{target_id} is not a target of {graph}"
        raise glosses.GlossError(msg)
    if kind in glosses.KIND_FILES:
        node_dir = target_dir / "nodes" / rest
        file = node_dir / glosses.KIND_FILES[kind]
        if not rest or not file.is_file():
            msg = f"{target_id} has no {glosses.KIND_FILES[kind]} of a node {rest!r}"
            raise glosses.GlossError(msg)
        lean = schemas.content_hash(file.read_bytes())
        fields: dict[str, Any] = {
            "subject": {"kind": kind, "node": rest, "module": None, "lean_hash": lean}
        }
        found = [v for v in glosses.load_versions(node_dir) if v.subject == (kind, rest, None)]
        return fields, node_dir, glosses.GLOSS_DIR, found
    if kind == glosses.DEFINITION:
        file = target_dir / glosses.DEFS_DIR / rest
        if not rest or not file.is_file():
            msg = f"{target_id} has no definition module {rest!r} under defs/"
            raise glosses.GlossError(msg)
        lean = schemas.content_hash(file.read_bytes())
        fields = {"subject": {"kind": kind, "node": None, "module": rest, "lean_hash": lean}}
        found = [v for v in glosses.load_versions(target_dir) if v.subject == (kind, None, rest)]
        return fields, target_dir, glosses.GLOSS_DIR, found
    if kind == "explainer":
        node, _, proof = rest.partition(":")
        node_dir = target_dir / "nodes" / node
        artifacts = explainers.merged_artifacts(node_dir) if node and node_dir.is_dir() else {}
        proof = proof or (explainers.first_proof(node_dir) or "") if node else proof
        if proof not in artifacts:
            msg = (
                f"{target_id}/{node or '?'} has no merged proof artifact {proof or '(none)'}; its "
                f"artifacts are {', '.join(f'{p} {h}' for h, p in artifacts.items()) or 'none'}"
            )
            raise glosses.GlossError(msg)
        fields = {"node": node, "proof": proof}
        found = [v for v in explainers.versions(node_dir) if v.subject[2] == proof]
        return fields, node_dir, explainers.EXPLAINER_DIR, found
    msg = (
        f"{subject!r} is not a subject: statement:<node>, witness:<node>, relation:<node>, "
        "definition:<module> or explainer:<node>[:<proof hash>]"
    )
    raise glosses.GlossError(msg)


def _gloss_revise(args: argparse.Namespace, graph: Path) -> int:
    """R12: the head's text under new front matter — supersedes the head, the subject's current
    ``lean_hash`` (or the proof), the reviser as author — or a fresh chain where there is none."""
    fields, parent, directory, found = _gloss_subject(graph, args.target_id, args.subject)
    chains = glosses.chains(found, glosses.withdrawn_versions(parent, directory))
    if args.chain:
        chain = glosses.chain_of(chains, args.chain)
        if chain is None:
            msg = f"no chain on {args.subject} holds a version {args.chain}"
            raise glosses.GlossError(msg)
        head = chain.current
        if head is None:
            msg = f"every version of the chain holding {args.chain[:12]}… is withdrawn"
            raise glosses.GlossError(msg)
    else:
        live = [c.current for c in chains if c.current is not None]
        if len(live) > 1:
            msg = (
                f"{args.subject} has {len(live)} chains, with heads "
                f"{', '.join(v.hash for v in live)}; name one with --chain"
            )
            raise glosses.GlossError(msg)
        head = live[0] if live else None
    licence = args.licence
    body = _NEW_GLOSS_BODY if directory == glosses.GLOSS_DIR else _NEW_EXPLAINER_BODY
    if head is not None:
        old, body = glosses.split_front_matter(head.path.read_text(encoding="utf-8"))
        licence = str((old or {}).get("licence") or licence)
        if directory != glosses.GLOSS_DIR and not body.lstrip().startswith("## "):
            body = "## The idea\n\n" + body.lstrip()  # an explainer filed before F20
    # F21-R6: the version the service writes; drafted_with is the person's to fill in when a
    # model helped (D-23), null for their own words
    schema = "gloss/v2" if directory == glosses.GLOSS_DIR else "explainer/v2"
    doc: dict[str, Any] = {
        "schema": schema,
        "target": args.target_id,
        **fields,
        "supersedes": head.hash if head is not None else None,
        "author": args.by,
        "drafter": None,
        "date": _intake_date(args)[:10],
        "licence": licence,
        "drafted_with": None,
    }
    text = "---\n" + yaml.safe_dump(doc, sort_keys=False, allow_unicode=True) + "---\n" + body
    out: Path = args.out or Path.cwd() / f"{args.target_id}-{args.subject.replace(':', '-')}.md"
    out.write_text(text, encoding="utf-8")
    summary = {
        "ok": True,
        "target": args.target_id,
        "subject": args.subject,
        "supersedes": doc["supersedes"],
        "out": str(out),
        "next": f"edit it, then: opn-gate gloss file {out} --graph {graph}",
    }
    sys.stdout.write(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    return EXIT_PASS


_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _gloss_destination(graph: Path, doc: dict[str, Any]) -> Path:
    """Where an edited gloss or explainer is filed, from its front matter alone."""
    target = doc.get("target")
    if not isinstance(target, str) or not _ID_RE.match(target):
        msg = "the front matter names no target"
        raise glosses.GlossError(msg)
    target_dir = graph / "targets" / target
    if doc.get("schema") in glosses.SCHEMAS:
        subject = doc.get("subject") if isinstance(doc.get("subject"), dict) else {}
        assert isinstance(subject, dict)
        if subject.get("kind") == glosses.DEFINITION:
            return target_dir / glosses.GLOSS_DIR
        node = subject.get("node")
        directory = glosses.GLOSS_DIR
    elif doc.get("schema") in explainers.RECORD_SCHEMAS:
        node = doc.get("node")
        directory = "explainer"
    else:
        msg = f"the front matter declares {doc.get('schema')!r}, not a gloss or explainer record"
        raise glosses.GlossError(msg)
    if not isinstance(node, str) or not _ID_RE.match(node):
        msg = "the front matter names no node"
        raise glosses.GlossError(msg)
    return target_dir / "nodes" / node / directory


def _gloss_file(args: argparse.Namespace, graph: Path, settings: config.Settings) -> int:
    """R12: name the edited file by its hash, place it, and hold it to what the gate would
    (R1 to R6) with the same classifier and checks; on any problem remove it again."""
    text = _read_flag_file(args.path, "path")
    try:
        doc, _ = glosses.split_front_matter(text)
    except ValueError as exc:
        raise glosses.GlossError(str(exc)) from exc
    if doc is None:
        msg = f"{args.path} has no front matter; start from opn-gate gloss revise"
        raise glosses.GlossError(msg)
    directory = _gloss_destination(graph, doc)
    data = text.encode("utf-8")
    dest = directory / f"{schemas.content_hash(data)}.md"
    if dest.exists():
        msg = f"{dest.relative_to(graph).as_posix()} is already filed"
        raise glosses.GlossError(msg)
    try:
        curators = modes.load_curators(graph)
    except modes.CuratorsError as exc:
        raise CliError(str(exc)) from exc
    created = not directory.exists()
    directory.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    rel = dest.relative_to(graph).as_posix()
    classification = modes.classify(
        [Change("A", rel)],
        author=args.author or settings.pr_author,
        curators=curators,
        graph_root=graph,
        service_login=settings.service_login,
    )
    problems = list(classification.problems)
    if classification.ok:
        problems.extend(modes.check(graph, classification))
    if problems:
        dest.unlink()
        if created:
            directory.rmdir()
        refused = {
            "ok": False,
            "path": rel,
            "problems": [d.as_dict(settings.diagnostic_max_bytes) for d in problems],
        }
        sys.stdout.write(json.dumps(refused, indent=2, ensure_ascii=False) + "\n")
        for d in problems:
            sys.stderr.write(f"opn-gate: {d.code}: {d.message}\n")
        return EXIT_FAIL
    filed = {
        "ok": True,
        "written": [rel],
        "hash": dest.stem,
        "warnings": [d.as_dict() for d in modes.warnings(graph, classification)],
    }
    return _emit_curator(filed, graph, args.branch, f"gloss: file {rel}")


def _gloss_sign(args: argparse.Namespace, graph: Path) -> int:
    """R8, R12: a gloss signature, signed with the signer's own key, beside the gloss it signs —
    found under the target or any of its nodes."""
    target_dir = layout.graph_nodes_dir(graph, args.target_id).parent
    if not target_dir.is_dir():
        msg = f"{args.target_id} is not a target of {graph}"
        raise CliError(msg)
    nodes = target_dir / "nodes"
    candidates = [target_dir, *sorted(p for p in nodes.iterdir() if p.is_dir())]
    parent = next(
        (p for p in candidates if (p / glosses.GLOSS_DIR / f"{args.gloss}.md").is_file()),
        None,
    )
    if parent is None:
        msg = f"no gloss {args.gloss[:12]}… is on {args.target_id}; nothing to sign"
        raise glosses.GlossError(msg)
    node_id = None if parent == target_dir else parent.name
    path = glosses.sign(
        parent,
        args.gloss,
        target_id=args.target_id,
        node_id=node_id,
        signer_login=args.by,
        date=_intake_date(args),
        key_path=args.key.resolve(),
        signer=signed.default_signer(),
        approves=args.sections,
    )
    doc = {
        "ok": True,
        "target": args.target_id,
        "node": node_id,
        "gloss": args.gloss,
        "signer": args.by,
        "sections": args.sections,
        "written": [path.resolve().relative_to(graph.resolve()).as_posix()],
    }
    message = f"gloss: {args.by} signed {args.gloss[:12]} on {node_id or args.target_id}"
    return _emit_curator(doc, graph, args.branch, message)


def run_writeup(args: argparse.Namespace, settings: config.Settings) -> int:
    """F15-R6: ``writeup record`` — one signed record that a paper or note exists."""
    graph = _intake_graph(args)
    directory = intake.target_dir(graph, args.target_id)
    if not directory.is_dir():
        msg = f"{args.target_id} is not a target of {graph}"
        raise CliError(msg)
    path = writeup.write(
        directory,
        kind=args.kind,
        title=args.title,
        url=args.url,
        date=_intake_date(args),
        signer_login=args.by,
        key_path=args.key.resolve(),
        signer=signed.default_signer(),
    )
    doc = {
        "ok": True,
        "target": args.target_id,
        "kind": args.kind,
        "signer": args.by,
        "written": [path.resolve().relative_to(graph.resolve()).as_posix()],
    }
    return _emit_curator(doc, graph, args.branch, f"writeup: {args.kind} on {args.target_id}")


# --- qa (F12-R3, R4) ------------------------------------------------------------------------------


def _qa_context(
    args: argparse.Namespace, settings: config.Settings, graph: Path, target_id: str
) -> RunContext:
    """The root's node directory as a ``node_context``: the screens are checks on one node in a
    graph checkout, sandboxed the way admission is (C9)."""
    target_dir = intake.target_dir(graph, target_id)
    if not target_dir.is_dir():
        msg = f"no such target: {target_id} under {graph}"
        raise CliError(msg)
    root = qa.root_node(target_dir)
    node_args = argparse.Namespace(**vars(args))
    node_args.node_dir = layout.graph_nodes_dir(graph, target_id) / root
    return node_context(node_args, settings, prefix="opn-qa-", sandboxed=bool(args.sandbox))


def run_qa(args: argparse.Namespace, settings: config.Settings) -> int:  # noqa: PLR0911
    graph = _intake_graph(args)
    date = _intake_date(args)
    target_dir = intake.target_dir(graph, args.target_id)
    if args.action == "route":
        root = qa.root_node(target_dir)
        node = curator.load_node(
            layout.graph_nodes_dir(graph, args.target_id), args.target_id, root
        )
        written = qa.route_finding(
            target_dir,
            node,
            args.claim,
            reading=args.reading,
            defect_class=args.defect_class,
            contributor=args.by,
            date=date,
            note=args.note,
        )
        doc: dict[str, Any] = {
            "ok": True,
            "target": args.target_id,
            "routed": args.claim,
            "reading": args.reading,
            "written": [written],
        }
        return _emit_curator(doc, graph, args.branch, f"qa: route {args.claim} ({args.reading})")
    if args.action == "relevance":
        signed = qa.sign_relevance(
            graph, args.target_id, args.variant, text=args.text, signer=args.by, date=date
        )
        doc = {
            "ok": True,
            "target": args.target_id,
            "variant": args.variant,
            "written": [signed.resolve().relative_to(graph.resolve()).as_posix()],
        }
        return _emit_curator(doc, graph, args.branch, f"qa: relevance of {args.variant}")
    if args.action == "attempt":
        ledger = qa.record_attempt(
            target_dir,
            venue=args.venue,
            system=args.system,
            date=args.attempt_date,
            url=args.url,
            statement_hash=args.statement_hash,
            note=args.note,
        )
        state = qa.attempts_state(target_dir)
        doc = {
            "ok": True,
            "target": args.target_id,
            "attempts": state.as_dict(),
            "written": [ledger.resolve().relative_to(graph.resolve()).as_posix()],
        }
        return _emit_curator(doc, graph, args.branch, f"qa: attempt on {args.target_id}")
    if args.action == "backtranslate":
        layer = qa.backtranslate(target_dir, args.subject, model=_model_client(settings), date=date)
        return _emit_layer(layer, graph, args)
    ctx = _qa_context(args, settings, graph, args.target_id)
    if args.action == "brief":
        layer = qa.brief(
            ctx,
            args.subject,
            model=_model_client(settings),
            date=date,
            timeout_s=settings.qa_attempt_budget_s,
        )
        return _emit_layer(layer, graph, args)
    if args.action == "equivalence":
        if args.subject != fidelity.ROOT_SUBJECT:
            msg = "an equivalence is between the root and another node; the subject is `root`"
            raise CliError(msg)
        layer = qa.equivalence(
            ctx,
            args.other,
            date=date,
            attempt_budget_s=settings.qa_attempt_budget_s,
            formalization=args.formalization,
        )
        return _emit_layer(layer, graph, args)
    run = qa.screen(
        ctx,
        args.subject,
        date=date,
        attempt_budget_s=settings.qa_attempt_budget_s,
        subject_budget_s=settings.qa_subject_budget_s,
        contributor=args.by,
    )
    doc = {
        "ok": run.clean,
        "target": args.target_id,
        "sandboxed": bool(args.sandbox),
        **run.as_dict(),
    }
    if args.branch:
        _curator_branch(
            graph, args.branch, f"qa: screen {args.target_id} {args.subject}", run.written
        )
        doc["branch"] = args.branch
        doc["next"] = f"git push -u origin {args.branch} && gh pr create --fill"
    sys.stdout.write(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
    if not run.clean:
        what = (
            f"findings: {', '.join(r.check for r in run.findings)}"
            if run.findings
            else "not a clean pass: " + ", ".join(r.check for r in run.rows if r.verdict != "pass")
        )
        sys.stderr.write(f"opn-gate: qa screen {args.target_id}/{args.subject}: {what}\n")
    # R3: a success is a rejection — a finding exits non-zero; so does anything short of a
    # clean pass, because an inconclusive screen is not one either (C7).
    return EXIT_PASS if run.clean else EXIT_FAIL


def _model_client(settings: config.Settings) -> models.ModelClient:
    """The model seam, or a usage error before any work when no key is configured (C8)."""
    if not settings.model_api_key:
        msg = (
            "OPENROUTER_API_KEY is not set; the brief and the back-translation ask a model "
            "(F12-R6, R7) and the key lives in the curator's .env (C8)"
        )
        raise CliError(msg)
    return models.HttpxModelClient(settings.model_api_key, settings.model)


def _emit_layer(layer: qa.LayerRun, graph: Path, args: argparse.Namespace) -> int:
    doc: dict[str, Any] = {"target": args.target_id, **layer.as_dict()}
    if args.branch:
        message = f"qa: {args.action} {args.target_id} {args.subject}"
        _curator_branch(graph, args.branch, message, doc["written"])
        doc["branch"] = args.branch
        doc["next"] = f"git push -u origin {args.branch} && gh pr create --fill"
    sys.stdout.write(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
    if not layer.ok:
        sys.stderr.write(f"opn-gate: qa {args.action}: {layer.row.note}\n")
    return EXIT_PASS if layer.ok else EXIT_FAIL


def last_progress_merge(graph: Path, target_id: str) -> datetime | None:
    """When the target's nodes last changed on ``main``'s history — the latest commit touching
    them, which is a merge or the bot's products commit (D-33 a). ``None`` for a bare tree."""
    if _git(graph, "rev-parse", "--is-inside-work-tree").returncode != 0:
        return None
    proc = _git(graph, "log", "-1", "--format=%cI", "--", f"targets/{target_id}/nodes")
    when = proc.stdout.strip()
    if proc.returncode != 0 or not when:
        return None
    return datetime.fromisoformat(when).astimezone(UTC)


def run_missing_library(args: argparse.Namespace, settings: config.Settings) -> int:
    graph, target_id = _graph_and_target(args)
    report = curator.missing_library_report(graph, target_id, threshold=args.threshold)
    doc = {
        "target": target_id,
        "threshold": args.threshold,
        "lemmas": [m.as_dict() for m in report],
        "created": [],  # D-13, F08-Q3: the curator proposes; nothing is created here
    }
    sys.stdout.write(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
    return EXIT_PASS


def run_ledger(  # noqa: PLR0911 — one return per kind of merge
    args: argparse.Namespace, settings: config.Settings
) -> int:
    """F07-R12, F08-R13: what a merge earns, written to the identity's ledger.

    The proof line for a merged proof or partial assembly, the attempts line for the first
    postmortem of each route class, the statement line for an admitted proposal (never a hole,
    D-31; never a revision, D-19). Nothing for an alternate proof (credited at write-up, D-25),
    the tutorial node (D-27), a curator's proof on their own target (D-21) or any other mode, and
    every refusal says which decision refused it. A merged gloss or explainer signature credits
    the signed version's author with the write-up line (F21-R3, D-19 v3.31); the version itself
    earns nothing (R4). A merged pair-proof record credits its author with the review line under
    the target's root (F26-T18); no other review record earns one at merge.
    """
    graph, commit = _checkout_and_commit(args.graph, args.commit)
    changes = commit_changes(graph, commit)
    corrections = _credit_corrections(changes)
    if corrections:
        return _apply_credit_corrections(graph, commit, corrections)
    signatures = _added_signatures(changes)
    if signatures:
        return _credit_signed_versions(graph, commit, signatures)
    classification = modes.classify(changes, author=settings.pr_author)
    mode = classification.mode
    nothing: dict[str, Any] = {"earned": False, "commit": commit}
    if mode in ("proof", "partial", "append", "registration"):
        return _write_merge_entries(graph, commit, classification, nothing)
    if mode == "pair-proof":
        added = {c.path for c in changes if c.status == "A"}
        return _credit_pair_proofs(graph, commit, classification, added)
    if mode == "alternate":
        nothing["reason"] = "an alternate proof is credited at write-up, not when it merges (D-25)"
        return _say(nothing)
    roles = {loc.role for loc in classification.located}
    if mode != "proposal" or classification.admit is None or "node" not in roles:
        nothing["reason"] = f"a merged {mode} pull request earns no ledger line (D-19)"
        return _say(nothing)
    target_id, node_id = str(classification.target_id), classification.admit
    meta = schemas.load_yaml(layout.graph_nodes_dir(graph, target_id) / node_id / "META.yaml")
    identity = proposer_of(graph, commit)
    entry = ledger.statement_entry(
        identity=identity,
        target=target_id,
        node=node_id,
        origin=str(meta.get("origin")),
        merge_commit=commit,
        date=graphmod.commit_timestamp(graph, commit),
        tooling=ledger.statement_tooling(meta),
        tutorial=bool(meta.get("tutorial", False)),
        supersedes=str(meta["supersedes"]) if meta.get("supersedes") else None,
    )
    if entry is None:
        nothing["reason"] = f"{node_id} ({meta.get('origin')}) earns no statement line (D-19, D-31)"
        sys.stdout.write(json.dumps(nothing, indent=2) + "\n")
        return EXIT_PASS
    try:
        path = ledger.record(graph, identity, entry)
    except schemas.SchemaError as exc:
        nothing["reason"] = f"identity {identity!r} cannot hold a ledger: {exc}"
        sys.stdout.write(json.dumps(nothing, indent=2) + "\n")
        return EXIT_PASS
    assert path is not None
    doc = {
        "earned": True,
        "identity": identity,
        "node": node_id,
        "line": entry.line,
        "written": path.resolve().relative_to(graph).as_posix(),
    }
    sys.stdout.write(json.dumps(doc, indent=2) + "\n")
    return EXIT_PASS


def _credit_pair_proofs(
    graph: Path, commit: str, classification: modes.Classification, added: set[str]
) -> int:
    """F26-T18 (R8, D-19): each pair-proof record the merge added earns its ``author`` the
    review line, under the target's root, its ``artifact`` the record's path under the target.
    The identity is the record's, not ``proposer_of``: the service opens the pull request for the
    author it writes into the record (F18-Q7's precedent), and the gate held a hand-opened one to
    its opener before the merge. A replay of the merge (F07-T33) credits nothing twice. The job's
    re-check after the merge does not gate the credit: the gate checked the record in the
    sandbox before it merged (F26-T17), as it does every merged proof."""
    date = graphmod.commit_timestamp(graph, commit)
    credited: list[dict[str, Any]] = []
    skipped: list[str] = []
    written: set[str] = set()
    for loc in classification.located:
        if loc.role != "pair-proof" or loc.path not in added:
            continue
        try:
            record = schemas.load_yaml(graph / loc.path, "pair-proof/v1")
            root = graphmod.load_target(graph, loc.target_id).root
        except (schemas.SchemaError, graphmod.GraphError) as exc:
            skipped.append(f"{loc.path} earns nothing: {exc}")
            continue
        identity = str(record["author"])
        entry = ledger.review_entry(
            target=loc.target_id,
            node=root,
            artifact=loc.path.split(f"targets/{loc.target_id}/", 1)[1],
            merge_commit=commit,
            date=date,
            models=[str(m) for m in record["models"]],
        )
        try:
            doc = ledger.load(graph, identity)
            if ledger.holds(doc, entry):
                skipped.append(f"{loc.path} is already credited to {identity} (F07-T33)")
                continue
            path = ledger.write(graph, ledger.append(doc, entry))
        except schemas.SchemaError as exc:
            skipped.append(f"identity {identity!r} cannot hold a ledger: {exc}")
            continue
        written.add(path.resolve().relative_to(graph.resolve()).as_posix())
        credited.append(
            {"identity": identity, "line": entry.line, "node": root, "artifact": entry.artifact}
        )
    if not credited:
        return _say(
            {
                "earned": False,
                "commit": commit,
                "reason": skipped[0] if skipped else "the merge added no pair-proof record",
                "skipped": skipped,
            }
        )
    first = credited[0]
    return _say(
        {
            "earned": True,
            "commit": commit,
            "identity": first["identity"],
            "node": first["node"],
            "line": "review",
            "entries": credited,
            "skipped": skipped,
            "written": sorted(written),
        }
    )


def _credit_corrections(changes: list[Change]) -> list[paths.Located]:
    """F07-T66: the credit corrections a merge added. Read from the paths, not from the mode: the
    curator rule consults ``curators.json`` and the pull request's author, which this step is not
    handed, and the merge has already passed that rule at its gate run."""
    found = (paths.locate(c.path) for c in changes if c.status == "A")
    return [loc for loc in found if loc is not None and loc.role == "credit-correction"]


#: F21-R3: the signature records a write-up credit is read from, every version of each.
_SIGNATURE_SCHEMAS: dict[str, tuple[str, ...]] = {
    "explainer-signature": tuple(sorted(explainers.SCHEMAS)),
    "gloss-signature": tuple(sorted(glosses.SIGNATURE_SCHEMAS)),
}


def _added_signatures(changes: list[Change]) -> list[paths.Located]:
    """F21-R3: the gloss and explainer signatures a merge added, read from the paths."""
    found = (paths.locate(c.path) for c in changes if c.status == "A")
    return [loc for loc in found if loc is not None and loc.role in _SIGNATURE_SCHEMAS]


def _signer_names(graph: Path, login: str) -> frozenset[str]:
    """The names a signer is known by: the login, and the pseudonym ``curators.json`` pairs it
    with, read in the direction ``modes.acting_names`` allows for a host login (login to its
    pseudonym, never a login to a login). A steward has no pairing on the record (Stage 0), so
    a steward is known by the login alone."""
    try:
        paired = modes.load_curators(graph).pseudonym_of(login)
    except modes.CuratorsError:
        paired = None
    return frozenset({login, paired} if paired else {login})


def _signed_version(
    graph: Path, loc: paths.Located
) -> tuple[dict[str, Any], glosses.Version | None, Path]:
    """The signature record, the version it signs (``glosses.Version`` or ``None`` when absent)
    and the directory holding the version's ``gloss/`` or ``explainer/``."""
    doc = schemas.load_yaml(graph / loc.path)
    if doc.get("schema") not in _SIGNATURE_SCHEMAS[loc.role]:
        msg = f"{loc.path} is not one of {', '.join(_SIGNATURE_SCHEMAS[loc.role])}"
        raise schemas.SchemaError(msg)
    if loc.node_id is not None:
        parent = layout.graph_nodes_dir(graph, loc.target_id) / loc.node_id
    else:
        parent = graph / "targets" / loc.target_id
    if loc.role == "gloss-signature":
        digest, versions = str(doc["gloss"]), glosses.load_versions(parent)
    else:
        digest, versions = str(doc["explainer"]), explainers.versions(parent)
    return doc, next((v for v in versions if v.hash == digest), None), parent


def _version_tooling(path: Path) -> str:
    """The model and tooling a version's author declared (``drafted_with``, gloss/v2 and
    explainer/v2, F21-R6), or ``undeclared``."""
    try:
        front, _ = glosses.split_front_matter(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return ledger.UNDECLARED
    declared = (front or {}).get("drafted_with")
    return declared if isinstance(declared, str) and declared.strip() else ledger.UNDECLARED


def _credit_signed_versions(graph: Path, commit: str, signatures: list[paths.Located]) -> int:
    """F21-R3 (D-19 v3.31): each added signature credits the author of the version it signs with
    one write-up line — not ``proposer_of``, who is the signer — unless the version is a draft,
    the signer wrote it, or it is already credited (Q3). Signatures are taken one at a time and
    each written before the next is read, so two signatures on one version in one merge credit
    once, and a replay of the merge (F07-T33) writes nothing. Every signature not credited says
    why."""
    date = graphmod.commit_timestamp(graph, commit)
    credited: list[dict[str, Any]] = []
    skipped: list[str] = []
    written: set[str] = set()
    for loc in signatures:
        try:
            doc, version, parent = _signed_version(graph, loc)
        except (schemas.SchemaError, KeyError) as exc:
            skipped.append(f"{loc.path} cannot be read as a signature: {exc}")
            continue
        if version is None:
            skipped.append(f"{loc.path} signs a version that is not on the record beside it")
            continue
        artifact = version.path.relative_to(parent).as_posix()
        # ledger/v1's node is required: a definition module's gloss sits under its target, so
        # its entry carries the target's id there (F21-T4).
        node = loc.node_id or loc.target_id
        try:
            entry, why = ledger.writeup_entry(
                author=version.author,
                signer_names=_signer_names(graph, str(doc["signer"])),
                target=loc.target_id,
                node=node,
                artifact=artifact,
                merge_commit=commit,
                date=date,
                tooling=_version_tooling(version.path),
                held_by=ledger.writeup_holder(
                    graph, target=loc.target_id, node=node, artifact=artifact
                ),
            )
            if entry is None:
                skipped.append(why)
                continue
            assert version.author is not None  # writeup_entry credits only an authored version
            path = ledger.record(graph, version.author, entry)
        except schemas.SchemaError as exc:
            skipped.append(f"identity {version.author!r} cannot hold a ledger: {exc}")
            continue
        assert path is not None
        written.add(path.resolve().relative_to(graph.resolve()).as_posix())
        credited.append(
            {"identity": version.author, "line": entry.line, "node": node, "artifact": artifact,
             "signature": loc.path, "why": why}
        )  # fmt: skip
    if not credited:
        return _say(
            {
                "earned": False,
                "commit": commit,
                "reason": skipped[0] if skipped else "the merge added no signature (R3)",
                "skipped": skipped,
            }
        )
    first = credited[0]
    return _say(
        {
            "earned": True,
            "commit": commit,
            "identity": first["identity"],
            "node": first["node"],
            "line": "write-up",
            "entries": credited,
            "skipped": skipped,
            "written": sorted(written),
        }
    )


def _apply_credit_corrections(graph: Path, commit: str, corrections: list[paths.Located]) -> int:
    """F07-T66 (D-18, D-19 v3.27): apply each merged correction to the ledger. A curator's
    correction earns no line itself (D-19: a correction is not an artifact); applying one twice
    writes nothing, so a replay of this merge (F07-T33) is harmless."""
    written: set[str] = set()
    for loc in corrections:
        doc = schemas.load_yaml(graph / loc.path, ledger.CORRECTION_SCHEMA)
        for path in ledger.apply_correction(graph, doc, target=loc.target_id):
            written.add(path.resolve().relative_to(graph.resolve()).as_posix())
    return _say(
        {
            "earned": False,
            "commit": commit,
            "reason": "a credit correction earns no line; it moves one (D-19 v3.27)",
            "corrected": [loc.path for loc in corrections],
            "written": sorted(written),
        }
    )


def run_stewards(args: argparse.Namespace, settings: config.Settings) -> int:
    """F15-R12: the active stewards of a target from the merged tree, and the ``· cc @login …``
    suffix the bot commit carries — validated against the login grammar, so a record cannot put
    anything else into a commit message. Empty for a target with none, or none curated."""
    graph = _intake_graph(args)
    directory = intake.target_dir(graph, args.target)
    active = steward.active(directory, signed.default_signer()) if directory.is_dir() else []
    logins = [s.login for s in active]
    return _say(
        {
            "target": args.target,
            "active": [s.as_dict() for s in active],
            "logins": logins,
            "mention": postmerge.mention_line(logins),
        }
    )


def _say(doc: dict[str, Any]) -> int:
    sys.stdout.write(json.dumps(doc, indent=2) + "\n")
    return EXIT_PASS


def _write_merge_entries(
    graph: Path, commit: str, classification: modes.Classification, nothing: dict[str, Any]
) -> int:
    """R12 for the building modes and appends: every entry the merge earns, written once."""
    identity = proposer_of(graph, commit)
    date = graphmod.commit_timestamp(graph, commit)
    tooling = ledger.merge_tooling(graph, commit)
    automation = ledger.merge_automation(graph, commit)  # F25-R3: the block, or None
    try:
        doc = ledger.load(graph, identity)
        earned, skipped, doc = _merge_entries(
            graph,
            classification,
            identity=identity,
            commit=commit,
            date=date,
            tooling=tooling,
            automation=automation,
            doc=doc,
        )
    except schemas.SchemaError as exc:
        nothing["reason"] = f"identity {identity!r} cannot hold a ledger: {exc}"
        return _say(nothing)
    if not earned:
        nothing["reason"] = (
            skipped[0] if skipped else f"the merge earns nothing ({classification.mode})"
        )
        nothing["skipped"] = skipped
        return _say(nothing)
    try:
        path = ledger.write(graph, doc)
    except schemas.SchemaError as exc:
        nothing["reason"] = f"identity {identity!r} cannot hold a ledger: {exc}"
        return _say(nothing)
    first = earned[0]
    return _say(
        {
            "earned": True,
            "commit": commit,
            "identity": identity,
            "node": first.node,
            "line": first.line,
            "entries": [{"line": e.line, "node": e.node, "artifact": e.artifact} for e in earned],
            "skipped": skipped,
            "written": path.resolve().relative_to(graph.resolve()).as_posix(),
        }
    )


def _merge_entries(  # noqa: PLR0912, PLR0913, PLR0915 — one argument per fact, one branch per line
    graph: Path,
    classification: modes.Classification,
    *,
    identity: str,
    commit: str,
    date: str,
    tooling: str,
    doc: dict[str, Any],
    automation: dict[str, Any] | None = None,
) -> tuple[list[ledger.Entry], list[str], dict[str, Any]]:
    """The entries a proof, partial or append merge earns, the reasons for what it does not, and
    the ledger with the earned entries appended (validated as it grows, so a second postmortem of
    a class in the same merge is refused against the first — D-13). ``automation`` is what the
    merge's attestation declared (F25-R3), carried on every entry the merge earns."""
    earned: list[ledger.Entry] = []
    skipped: list[str] = []
    if classification.mode == "registration":
        # F25 (D-19 v3.37): a merged registration record earns the upstreaming line for the
        # curator or steward it names, who the gate held to be the pull request's actor.
        for loc in classification.located:
            if loc.role != "registration":
                continue
            record = schemas.load_yaml(graph / loc.path, "registration/v1")
            if str(record["submitted_by"]) != identity:
                skipped.append(
                    f"{loc.path} names {record['submitted_by']}, not {identity}: nothing earned"
                )
                continue
            credited = ledger.registration_entry(
                identity=identity, target=loc.target_id, node=str(record["proof"]["node"]),
                artifact=loc.path.split(f"targets/{loc.target_id}/", 1)[1],
                merge_commit=commit, date=date,
            )  # fmt: skip
            doc = ledger.append(doc, credited)
            earned.append(credited)
        if not earned and not skipped:
            skipped.append("a registration merge with no registration record earns nothing")
        return earned, skipped, doc
    wanted = {"proof": ("proof",), "partial": ("partial",), "append": ("postmortem",)}
    roles = wanted[str(classification.mode)]
    located = [loc for loc in classification.located if loc.role in roles and loc.node_id]
    if not located:
        skipped.append(
            f"a merged {classification.mode} earns the attempts line only for a postmortem "
            "(D-13); an annex or approach record earns nothing (D-31, D-14)"
        )
        return earned, skipped, doc
    for loc in located:
        target_id, node_id = loc.target_id, str(loc.node_id)
        node_dir = layout.graph_nodes_dir(graph, target_id) / node_id
        meta = schemas.load_yaml(node_dir / "META.yaml")
        tutorial = bool(meta.get("tutorial", False))
        artifact = loc.path.split(f"/nodes/{node_id}/", 1)[1]
        if tutorial:
            skipped.append(f"{node_id} is the tutorial node, which earns no credit (D-27)")
            continue
        entry: ledger.Entry | None
        if loc.role == "postmortem":
            record = recordsmod.load_postmortem(graph / loc.path)
            route_class = str(record["route_class"])
            # F03-T23: an append has no attestation, so the record's own declaration (v2) is
            # what the line can carry; the merge's tooling stays the fallback.
            entry = ledger.postmortem_entry(
                doc, identity=identity, target=target_id, node=node_id, route_class=route_class,
                artifact=artifact, merge_commit=commit, date=date,
                tooling=ledger.postmortem_tooling(record, fallback=tooling),
                automation=automation,
            )  # fmt: skip
            if entry is None:
                skipped.append(
                    f"{identity} already earned the attempts line for route class "
                    f"{route_class!r} on {node_id} (D-13)"
                )
                continue
        elif loc.role == "proof" and node_imports.listed(node_dir):
            # F35-R7 (D-38 v3.53): a proof of a node that lists an import is its authors'
            # result. The line names them and is never a proof line, for the curator or for
            # anyone else, so D-21's bar is not asked.
            found = _imported_line(
                graph, node_dir, doc, target_id=target_id, artifact=artifact, commit=commit,
                date=date, tooling=tooling, automation=automation,
            )  # fmt: skip
            if isinstance(found, str):
                skipped.append(found)
                continue
            entry = found
        else:
            curator = intake.curator_of(graph / "targets" / target_id)
            bar = ledger.curator_bar(
                identity=identity, curator=curator, line="proof", target=target_id
            )
            if bar is not None:
                skipped.append(bar)
                continue
            entry = ledger.proof_entry(
                identity=identity, target=target_id, node=node_id,
                artifact_type="partial" if loc.role == "partial" else "proof",
                artifact=artifact, merge_commit=commit, date=date, tooling=tooling,
                curator=curator, automation=automation,
            )  # fmt: skip
            if entry is None:
                skipped.append(f"{node_id}'s {loc.role} earns no proof line (R12)")
                continue
        doc = ledger.append(doc, entry)
        earned.append(entry)
        if loc.role == "partial":
            # F32-R7, Q14 (D-12 v3.49): one proof line per hole the partial proved by carrying
            # its proof, credited to the partial's author, beside the partial's own line.
            doc = _append_born_proved(
                graph, doc, earned, target_id=target_id, parent=node_id, identity=identity,
                commit=commit, date=date, tooling=tooling, curator=curator, automation=automation,
            )  # fmt: skip
    return earned, skipped, doc


def _imported_line(  # noqa: PLR0913 — one argument per fact the entry records
    graph: Path,
    node_dir: Path,
    doc: dict[str, Any],
    *,
    target_id: str,
    artifact: str,
    commit: str,
    date: str,
    tooling: str,
    automation: dict[str, Any] | None,
) -> ledger.Entry | str:
    """F35-R7: the entry a merged proof of ``node_dir`` earns when its META lists imports, read
    from their records on the tree, or the reason nothing is written: a record that does not
    read (the authors cannot be named, and a line without them would be the thing R7 forbids),
    or a line the ledger already holds (a replay of the merge)."""
    try:
        imported = ledger.imported_block(
            [
                import_build.load_record(import_build.import_dir(graph, target_id, name))
                for name in node_imports.listed(node_dir)
            ]
        )
    except (OSError, schemas.SchemaError) as exc:
        return (
            f"{node_dir.name} lists an import whose record does not read, so its authors "
            f"cannot be named and nothing is written: {exc}"
        )
    entry = ledger.imported_entry(
        target=target_id, node=node_dir.name, artifact=artifact, merge_commit=commit,
        date=date, tooling=tooling, automation=automation, imported=imported,
    )  # fmt: skip
    if ledger.holds(doc, entry):
        return f"this line for {node_dir.name} is already on the ledger (a replay of the merge)"
    return entry


def _append_born_proved(  # noqa: PLR0913 — one argument per fact every entry records
    graph: Path,
    doc: dict[str, Any],
    earned: list[ledger.Entry],
    *,
    target_id: str,
    parent: str,
    identity: str,
    commit: str,
    date: str,
    tooling: str,
    curator: str | None,
    automation: dict[str, Any] | None,
) -> dict[str, Any]:
    """F32-R7: ``doc`` with the proof line of each hole of ``parent`` born proved in the merge
    appended (and each added to ``earned``), by hole id. The line is the partial's in every
    field but its node and artifact: the same author, merge, date, tooling and automation, read
    from the merge's own record (``ledger.merge_record``), and the same D-21 bar."""
    for hole_id, _record in ledger.born_proved(graph, commit, parent):
        entry = ledger.proof_entry(
            identity=identity, target=target_id, node=hole_id, artifact_type="proof",
            artifact="Proof.lean", merge_commit=commit, date=date, tooling=tooling,
            curator=curator, automation=automation,
        )  # fmt: skip
        if entry is not None:
            doc = ledger.append(doc, entry)
            earned.append(entry)
    return doc


def proposer_of(graph: Path, commit: str) -> str:
    """The ledger identity behind a merge: the author of the commits the merge brought in.

    F07-R2 puts the contributor's pseudonym in the submission commit's author, and D-23 puts the
    App in the committer. Reading the **second parent's** author was right only while a branch
    was never brought up to date: the graph's ruleset requires a branch to be up to date before
    it merges, so every pull request that is not first in the queue carries an "update branch"
    merge — authored by whoever pressed it — and that commit becomes the second parent.

    Found on graph PR #71 (2026-09-16), the first merged partial by an outside pseudonym: the
    ledger resolved the earner as the merger, and D-21 then barred the line because that identity
    curated the target, so the contributor earned nothing. Where the merger is not a curator it
    is worse — the contributor's proof line is written to the merger's ledger.

    So take the newest non-merge commit the merge actually introduced (reachable from the second
    parent, not from the first), which is the submission's own commit however many times the
    branch was updated. A merge that introduced nothing but merges falls back to the second
    parent, and a plain commit is its own author.
    """
    if _git(graph, "rev-parse", "--verify", "--quiet", f"{commit}^2").returncode != 0:
        return _git(graph, "log", "-1", "--format=%an", commit).stdout.strip()
    brought_in = _git(
        graph, "log", "--no-merges", "-1", "--format=%an", f"{commit}^1..{commit}^2"
    ).stdout.strip()
    if brought_in:
        return brought_in
    return _git(graph, "log", "-1", "--format=%an", f"{commit}^2").stdout.strip()


def _checkout_and_commit(graph_arg: Path, ref: str) -> tuple[Path, str]:
    graph = graph_arg.resolve()
    if _git(graph, "rev-parse", "--is-inside-work-tree").returncode != 0:
        msg = f"{graph} is not a git checkout"
        raise CliError(msg)
    commit = _git(graph, "rev-parse", "--verify", f"{ref}^{{commit}}").stdout.strip()
    if not commit:
        msg = f"unknown commit {ref!r}"
        raise CliError(msg)
    return graph, commit


def _out_dir(out: Path | None, prefix: str) -> Path:
    out_dir = (out or Path(tempfile.mkdtemp(prefix=prefix))).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir


def _sandboxed_context(  # noqa: PLR0913 — one argument per CLI flag
    graph: Path,
    commit: str,
    out_dir: Path,
    *,
    target: str | None,
    node: str,
    settings: config.Settings,
    image: str | None,
    no_build: bool,
) -> RunContext:
    """Export the tree at ``commit`` and build a RunContext whose toolchain is the sandbox."""
    tree = export_tree(graph, commit, out_dir / "tree")
    target_id = target or infer_target(tree)
    spec_path = layout.gate_spec_path(tree, target_id)
    try:
        spec = schemas.load_json(spec_path, "gate-spec/v1")
    except schemas.SchemaError as exc:
        msg = f"cannot load {spec_path}: {exc}"
        raise CliError(msg) from exc
    tag = image or ensure_image(spec, build=not no_build)
    node_dir = layout.graph_nodes_dir(tree, target_id) / node
    workdir = out_dir / "work"
    tc = sandbox.SandboxToolchain(
        tag, sandbox.Caps.from_spec(spec), read_only=[node_dir], read_write=[workdir]
    )
    return RunContext(
        graph_root=tree,
        claim=Claim(target_id, node),
        spec=spec,
        gate_spec_hash=schemas.content_hash(spec_path.read_bytes()),
        changes=commit_changes(graph, commit),
        workdir=workdir,
        toolchain=tc,
        settings=settings,
    )


def export_tree(graph: Path, commit: str, dest: Path) -> Path:
    """The graph's tree at ``commit`` as plain files (no .git), via git archive."""
    dest.mkdir(parents=True, exist_ok=True)
    archive = subprocess.run(
        ["git", "-C", str(graph), "archive", "--format=tar", commit],
        capture_output=True,
        check=True,
        env=git_environment(),
    )
    subprocess.run(["tar", "-x", "-C", str(dest)], input=archive.stdout, check=True)
    return dest


@contextmanager
def history_tree(graph: Path, commit: str, dest: Path) -> Iterator[Path]:
    """The graph at ``commit`` as a detached worktree, with the history ``export_tree`` drops:
    what a status derivation that asks commit ancestry (F08-T10) needs to agree with the
    products. Files written into it are scratch; the worktree is removed, and its registration
    in ``graph`` pruned, on the way out (F28-T12)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    added = subprocess.run(
        ["git", "-C", str(graph), "worktree", "add", "-q", "--detach", str(dest), commit],
        check=False,
        capture_output=True,
        text=True,
        env=git_environment(),
    )
    if added.returncode != 0:
        msg = f"could not check out {commit[:12]} at {dest}: {added.stderr.strip()}"
        raise CliError(msg)
    try:
        yield dest
    finally:
        subprocess.run(
            ["git", "-C", str(graph), "worktree", "remove", "--force", str(dest)],
            check=False,
            capture_output=True,
            env=git_environment(),
        )
        subprocess.run(
            ["git", "-C", str(graph), "worktree", "prune"],
            check=False,
            capture_output=True,
            env=git_environment(),
        )


def commit_changes(graph: Path, commit: str) -> list[Change]:
    """What ``commit`` changed against its first parent (a merge: the whole PR)."""
    parent = _git(graph, "rev-parse", "--verify", "--quiet", f"{commit}^")
    if parent.returncode != 0:
        return []
    diff = _git(graph, "diff", "--name-status", "--no-renames", f"{commit}^", commit)
    return paths.changes_from_name_status(diff.stdout)


def ensure_image(spec: dict[str, Any], *, build: bool) -> str:
    """The image every sandboxed run uses, from the graph's gate-spec alone (F10-R5, Q10).

    A graph that pins ``devcontainer_ref`` names the published image by digest, and that digest
    is what the authoritative gate, the precheck job, ``reproduce.sh`` and the devcontainer all
    run — pulled once if absent, never built. A graph that pins none (the fixtures, a graph
    before its first pin) gets the image built from ``gate/Dockerfile`` for its toolchain, as
    before; ``--no-build`` then requires it to be present already.
    """
    ref = spec.get("devcontainer_ref")
    if isinstance(ref, str) and ref:
        if sandbox.image_exists(ref):
            return ref
        log.info("pulling the pinned image %s", ref)
        started = time.monotonic()
        try:
            pulled = sandbox.pull_image(ref)
        except sandbox.SandboxError as exc:
            raise CliError(str(exc)) from exc
        log.info("pulled the pinned image in %.1f s", time.monotonic() - started)
        return pulled
    lean_toolchain = str(spec["lean_toolchain"])
    raw_sha = spec.get("mathlib_sha")
    mathlib_sha = str(raw_sha) if raw_sha else None
    tag = sandbox.image_tag(lean_toolchain, mathlib_sha)
    if sandbox.image_exists(tag):
        return tag
    if not build:
        msg = f"sandbox image {tag} is not present; build it from gate/Dockerfile"
        raise CliError(msg)
    log.info("building sandbox image %s", tag)
    return sandbox.build_image(GATE_DIR, lean_toolchain, mathlib_sha=mathlib_sha)


def infer_target(graph: Path) -> str:
    targets = sorted(p.name for p in (graph / "targets").iterdir() if p.is_dir())
    if len(targets) != 1:
        msg = f"--target is required; graph has targets {targets}"
        raise CliError(msg)
    return targets[0]


def _git(graph: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """``git -C <graph> ...`` on the graph checkout and nothing else: the repository variables
    git exports to a hook are dropped, or a pre-commit hook running the gate from a worktree
    would see ``--branch`` check out and stage in the repository that ran the hook (F08-Q18)."""
    return subprocess.run(
        ["git", "-C", str(graph), *args],
        capture_output=True,
        text=True,
        check=False,
        env=git_environment(),
    )


def git_environment() -> dict[str, str]:
    return config.child_environment(drop=config.GIT_REPO_VARIABLES)


def worktree_changes(graph: Path, base: str | None) -> list[Change] | None:
    """Tracked changes against ``base`` plus untracked files; ``None`` when not a git checkout."""
    if _git(graph, "rev-parse", "--is-inside-work-tree").returncode != 0:
        log.warning("%s is not a git checkout; step 2 runs without a diff", graph)
        return None
    ref = base or "HEAD"
    diff = _git(graph, "diff", "--name-status", "--no-renames", ref, "--")
    if diff.returncode != 0:
        msg = f"git diff against {ref!r} failed: {diff.stderr.strip()}"
        raise CliError(msg)
    changes = paths.changes_from_name_status(diff.stdout)
    untracked = _git(graph, "ls-files", "--others", "--exclude-standard")
    changes.extend(Change("A", line.strip()) for line in untracked.stdout.splitlines() if line)
    return changes


def clean_head(graph: Path) -> str | None:
    """HEAD's sha when the tree is exactly that commit; ``None`` for a dirty or non-git tree."""
    if _git(graph, "rev-parse", "--is-inside-work-tree").returncode != 0:
        return None
    status = _git(graph, "status", "--porcelain")
    if status.stdout.strip():
        return None
    head = _git(graph, "rev-parse", "HEAD")
    return head.stdout.strip() if head.returncode == 0 else None


if __name__ == "__main__":
    sys.exit(main())
