"""F35-T14: rehearse the import of an already-proved development on a throwaway graph clone.

    uv run python gate/tools/import_rehearsal.py --inputs <dir> --graph <clone> --work <dir> \
        [--sandbox --image <tag>] [--cache-port N] [--placeholder-grant] [--until <stage>]

The import of a development (D-38 v3.53) is six kinds of act in a fixed order (F35-Q25): the
intake, the import, the import build, each further node, each proof, and the products after
every merge. Each was built and tested apart. This tool plays all of them, in the order
``intake import-proof`` prints, against a **clone** of a graph, as the graph's own workflows
would: every pull request is a branch classified by the gate against its base, admitted or
gated where the classification asks, merged with a merge commit, re-derived on the merge,
signed, rendered and credited. It writes ``report.json`` with one row per step, and each row
is ``pass``, ``fail`` or ``not-attempted``: a step that could not be asked counts against the
verdict as a failure does (2026-09-12: a rehearsal that reports ready with steps skipped is
lying by omission).

What it never does: push, open a pull request, or touch a graph that is not the clone it was
handed. What it changes in that clone beyond the import itself, so the clone can stand in for
a graph after its re-pin (the report lists each under ``stand_ins``):

* the graph's ``schemas/`` gain the registry's new versions (``schemas.publish``), as a re-pin
  seeds them;
* ``keys/gate.pub`` becomes a key generated here, and that key signs;
* the new target's ``gate-spec.json`` pins the network commit this tool runs from, no image
  digest (the caller's ``--image`` is the image), and an olean cache served from this process
  over https with a certificate generated here;
* with ``--placeholder-grant``, a source that states no licence gets a grant block whose every
  field says it is a placeholder. The same import with no grant is shown refused first.

The inputs directory holds ``rehearsal.yaml`` and the files it names (the target record, the
statements, witnesses, relation proofs, acknowledgements, the vendoring plan, the proof
terms). Nothing of the vendored sources is printed or written to the report: file names,
counts, hashes and the gate's own messages only.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import functools
import http.server
import importlib.util
import io
import json
import logging
import os
import shutil
import ssl
import subprocess
import sys
import threading
import time
import traceback
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # gate/ on the path for opn_gate

from opn_gate import bounce, cli, config, groupings, import_build, schemas

ROOT = Path(__file__).resolve().parents[2]


def _sibling(name: str) -> Any:
    """A tool beside this one, loaded by path: ``gate/tools`` is a directory of scripts, not a
    package."""
    found = sys.modules.get(name)
    if found is not None:
        return found
    spec = importlib.util.spec_from_file_location(
        name, Path(__file__).resolve().parent / f"{name}.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


vendor_import = _sibling("vendor_import")
PASS, FAIL, SKIP = "pass", "fail", "not-attempted"
STAGES = ("vendor", "intake", "import", "build", "nodes", "proofs", "grouping")
#: Pull request numbers the clone's merges carry: far above any a live graph has used.
FIRST_PR = 900001
#: Rows about the drafted grouping and the paper's source, not about the import itself.
COMMENTARY = ("the drafted grouping", "the paper's source held")
PLACEHOLDER = "REHEARSAL PLACEHOLDER: no grant exists; this record is never published"
CONTAINER_NETWORK = "/opt/opn/network"


class StepError(Exception):
    """A step did not get the answer it must; ``detail`` goes into its row."""

    def __init__(self, why: str, detail: dict[str, Any] | None = None) -> None:
        super().__init__(why)
        self.detail = {"why": why, **(detail or {})}


@dataclass
class Row:
    name: str
    status: str
    seconds: float = 0.0
    detail: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "step": self.name,
            "status": self.status,
            "seconds": round(self.seconds, 1),
            **self.detail,
        }


@dataclass
class Called:
    """One gate command run in this process: its exit code and what it printed."""

    code: int
    out: str
    err: str

    @property
    def docs(self) -> list[Any]:
        """Every JSON document on stdout, in order (a command may print more than one)."""
        found: list[Any] = []
        decoder = json.JSONDecoder()
        text = self.out
        at = 0
        while at < len(text):
            while at < len(text) and text[at].isspace():
                at += 1
            if at >= len(text):
                break
            try:
                doc, at = decoder.raw_decode(text, at)
            except json.JSONDecodeError:
                break
            found.append(doc)
        return found

    @property
    def doc(self) -> dict[str, Any]:
        docs = [d for d in self.docs if isinstance(d, dict)]
        return docs[0] if docs else {}


@dataclass
class PullRequest:
    number: int
    branch: str
    title: str
    base: str
    head: str
    merge: str | None = None


def _tail(text: str, limit: int = 3000) -> str:
    return text if len(text) <= limit else "…" + text[-limit:]


@contextlib.contextmanager
def _environment(values: dict[str, str | None]) -> Iterator[None]:
    """``os.environ`` with ``values`` set (``None`` removes one), put back afterwards."""
    before = {key: os.environ.get(key) for key in values}
    try:
        for key, value in values.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        yield
    finally:
        for key, old in before.items():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return


class CacheServer:
    """The olean cache of the rehearsal: a directory served over https on the loopback, with a
    certificate made here. The gate reads its cache over https only (``objectstore.HttpStore``)
    and the import's oleans may not go to the real one, so this stands where the cache's
    CloudFront URL does; the fetch path itself runs unchanged."""

    def __init__(self, directory: Path, tls: Path, port: int) -> None:
        self.directory = directory
        self.tls = tls
        self.port = port
        self.bundle = tls / "ca-bundle.crt"
        self._server: http.server.ThreadingHTTPServer | None = None

    @property
    def url(self) -> str:
        return f"https://localhost:{self.port}/cache"

    def start(self) -> None:
        self.tls.mkdir(parents=True, exist_ok=True)
        (self.directory / "cache").mkdir(parents=True, exist_ok=True)
        key, cert = self.tls / "key.pem", self.tls / "cert.pem"
        made = subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "2",
                "-subj",
                "/CN=localhost",
                "-addext",
                "subjectAltName=DNS:localhost,IP:127.0.0.1",
                "-keyout",
                str(key),
                "-out",
                str(cert),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if made.returncode != 0:
            msg = f"openssl could not make the cache's certificate: {made.stderr.strip()[-400:]}"
            raise StepError(msg)
        system = ssl.get_default_verify_paths()
        roots = b""
        for candidate in (
            system.cafile,
            system.openssl_cafile,
            "/etc/ssl/certs/ca-certificates.crt",
        ):
            if candidate and Path(candidate).is_file():
                roots = Path(candidate).read_bytes()
                break
        self.bundle.write_bytes(roots + b"\n" + cert.read_bytes())
        handler = functools.partial(_QuietHandler, directory=str(self.directory))
        server = http.server.ThreadingHTTPServer(("127.0.0.1", self.port), handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(cert), str(key))
        server.socket = context.wrap_socket(server.socket, server_side=True)
        self.port = int(server.server_address[1])  # the port the system gave, when asked for 0
        self._server = server
        threading.Thread(target=server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    def publish(self, packed: Path, prefix: str) -> list[str]:
        """What ``import-build --upload`` does against S3, into the served directory."""
        dest = self.directory / "cache" / prefix
        dest.mkdir(parents=True, exist_ok=True)
        names: list[str] = []
        for item in sorted(packed.iterdir()):
            if item.is_file():
                shutil.copyfile(item, dest / item.name)
                names.append(f"{prefix}/{item.name}")
        return names


class Rehearsal:
    """One run. ``inputs`` is ``rehearsal.yaml`` as loaded; paths in it are relative to
    ``inputs_dir``."""

    def __init__(  # noqa: PLR0913 — one argument per way the caller shapes the run
        self,
        inputs_dir: Path,
        graph: Path,
        work: Path,
        *,
        sandbox: bool,
        image: str | None,
        cache: CacheServer | None,
        placeholder_grant: bool,
        staged_import: Path | None = None,
        no_toolchain: bool = False,
        until: str | None = None,
        network_commit: str | None = None,
        options: dict[str, Any] | None = None,
    ) -> None:
        self.inputs_dir = inputs_dir
        self.inputs: dict[str, Any] = yaml.safe_load(
            (inputs_dir / "rehearsal.yaml").read_text(encoding="utf-8")
        )
        self.graph = graph.resolve()
        self.work = work.resolve()
        self.sandbox = sandbox
        self.image = image
        self.cache = cache
        self.placeholder_grant = placeholder_grant
        self.staged_import = staged_import
        self.no_toolchain = no_toolchain
        self.until = until
        self.options = options
        self.network_commit = network_commit or self._network_head()
        self.rows: list[Row] = []
        self.stand_ins: list[str] = []
        self.next_pr = FIRST_PR
        self.target = str(self.inputs["target"])
        self.root = str(self.inputs.get("root") or self.target)
        self.curator = str(self.inputs["curator"])
        self.reviewer = str(self.inputs.get("reviewer") or "rehearsal-reviewer")
        self.import_name = ""
        self.import_dir: Path | None = None
        self.bare_import: Path | None = None
        self.staged_nodes: dict[str, Path] = {}
        self.plan: list[dict[str, Any]] = []
        self.key: Path | None = None

    # -- plumbing -----------------------------------------------------------------------------

    @staticmethod
    def _network_head() -> str:
        done = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
            env=config.child_environment(drop=config.GIT_REPO_VARIABLES),
        )
        return done.stdout.strip() if done.returncode == 0 else "0" * 40

    def git(self, *args: str, check: bool = True) -> str:
        done = subprocess.run(
            ["git", "-C", str(self.graph), *args],
            capture_output=True,
            text=True,
            check=False,
            env=config.child_environment(drop=config.GIT_REPO_VARIABLES),
        )
        if check and done.returncode != 0:
            msg = f"git {' '.join(args[:3])} failed: {done.stderr.strip()[-600:]}"
            raise StepError(msg)
        return done.stdout.strip()

    def opn(self, *argv: str, env: dict[str, str | None] | None = None) -> Called:
        """One ``opn-gate`` command, in this process, with what it printed."""
        out, err = io.StringIO(), io.StringIO()
        values: dict[str, str | None] = {"OPN_PR_AUTHOR": self.curator, **(env or {})}
        with _environment(values), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main(list(argv))
            except SystemExit as exc:  # argparse's own refusal
                code = int(exc.code) if isinstance(exc.code, int) else 2
        sys.stderr.write(err.getvalue())
        return Called(code, out.getvalue(), err.getvalue())

    def sandbox_args(self) -> list[str]:
        return ["--image", str(self.image), "--no-build"] if self.sandbox and self.image else []

    def step(self, name: str, body: Callable[[], dict[str, Any] | None]) -> bool:
        """Run one step; its row is ``pass`` with what it returns, or ``fail`` with why."""
        started = time.monotonic()
        sys.stderr.write(f"\n=== rehearsal: {name}\n")
        try:
            detail = body() or {}
            row = Row(name, PASS, time.monotonic() - started, detail)
        except StepError as exc:
            row = Row(name, FAIL, time.monotonic() - started, exc.detail)
        except Exception as exc:  # a crash is a finding, and the later steps still report
            row = Row(
                name,
                FAIL,
                time.monotonic() - started,
                {"why": f"{type(exc).__name__}: {exc}", "trace": _tail(traceback.format_exc())},
            )
        self.rows.append(row)
        sys.stderr.write(f"=== rehearsal: {name}: {row.status} ({row.seconds:.0f} s)\n")
        if row.status != PASS:
            sys.stderr.write(json.dumps(row.detail, indent=2, ensure_ascii=False)[:6000] + "\n")
        sys.stderr.flush()
        self.checkpoint()
        return row.status == PASS

    def checkpoint(self) -> None:
        """The report so far, on disk: a run that is killed still leaves what it had shown."""
        self.work.mkdir(parents=True, exist_ok=True)
        partial = {**self.report(), "ready": False, "verdict": "UNFINISHED"}
        (self.work / "report.json").write_text(
            json.dumps(partial, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )

    def skip(self, name: str, why: str) -> None:
        self.rows.append(Row(name, SKIP, 0.0, {"why": why}))
        sys.stderr.write(f"\n=== rehearsal: {name}: not attempted ({why})\n")

    def passed(self, name: str) -> bool:
        return any(r.name == name and r.status == PASS for r in self.rows)

    def path(self, key: str) -> Path | None:
        value = self.inputs.get(key)
        return (self.inputs_dir / str(value)).resolve() if value else None

    # -- pull requests, as the graph's workflows see them ---------------------------------------

    def open_pr(self, branch: str, title: str, change: Callable[[], None]) -> PullRequest:
        base = self.git("rev-parse", "main")
        self.git("checkout", "--quiet", "-B", branch, "main")
        try:
            change()
            self.git("add", "-A")
            self.git("commit", "--quiet", "-m", title)
            head = self.git("rev-parse", "HEAD")
        finally:
            # Whatever a refused change left behind does not ride into the next pull request.
            self.git("checkout", "--quiet", "--force", "main")
            self.git("clean", "-fdq")
        pr = PullRequest(self.next_pr, branch, title, base, head)
        self.next_pr += 1
        return pr

    def classify(self, base: str, head: str, *, author: str | None = None) -> Called:
        """``classify`` with the checkout at ``head``, as the graph's workflow has it (the
        classifier's own checks read the records from the working tree)."""
        self.git("checkout", "--quiet", "--detach", head)
        try:
            return self.opn(
                "classify",
                "--graph",
                str(self.graph),
                "--base",
                base,
                "--head",
                "HEAD",
                env={"OPN_PR_AUTHOR": author or self.curator},
            )
        finally:
            self.git("checkout", "--quiet", "--force", "main")

    def expect_mode(self, pr: PullRequest, mode: str) -> dict[str, Any]:
        """The gate's classification of the pull request: the mode it must be, no problems."""
        called = self.classify(pr.base, pr.head)
        doc = called.doc
        if called.code != 0 or doc.get("mode") != mode or doc.get("problems"):
            raise StepError(
                f"pull request {pr.branch!r} is not a clean {mode}",
                {
                    "exit": called.code,
                    "mode": doc.get("mode"),
                    "problems": doc.get("problems"),
                    "stderr": _tail(called.err),
                },
            )
        return doc

    def merge(self, pr: PullRequest) -> str:
        self.git("checkout", "--quiet", "main")
        message = f"Merge pull request #{pr.number} from rehearsal/{pr.branch}\n\n{pr.title}"
        self.git("merge", "--quiet", "--no-ff", "-m", message, pr.branch)
        pr.merge = self.git("rev-parse", "HEAD")
        return pr.merge

    def commit_main(self, message: str, *paths: str) -> str:
        self.git("add", "-A", "--", *(paths or (".",)))
        if not self.git("status", "--porcelain"):
            return self.git("rev-parse", "HEAD")
        self.git("commit", "--quiet", "-m", message)
        return self.git("rev-parse", "HEAD")

    def render(self, label: str) -> bool:
        """The post-merge render: the products over the tree as it now stands."""
        if self.no_toolchain:
            self.skip(f"products after {label}", "a render scans new statements in the image")
            return False

        def body() -> dict[str, Any]:
            called = self.opn(
                "products",
                "--graph",
                str(self.graph),
                "--commit",
                "HEAD",
                *self.sandbox_args(),
            )
            if called.code != 0:
                raise StepError(
                    "the products did not render",
                    {"answer": called.doc, "stderr": _tail(called.err)},
                )
            self.commit_main(f"rehearsal: products after {label}")
            return {"files": len(called.doc.get("files") or [])}

        return self.step(f"products after {label}", body)

    def credit(self, pr: PullRequest) -> dict[str, Any]:
        called = self.opn("ledger", "--graph", str(self.graph), "--commit", str(pr.merge))
        if called.code != 0:
            raise StepError("the ledger refused the merge", {"stderr": _tail(called.err)})
        return called.doc

    # -- the stages -----------------------------------------------------------------------------

    def prepare(self) -> None:
        def body() -> dict[str, Any]:
            self.git("config", "user.name", "opn-rehearsal")
            self.git("config", "user.email", "opn-rehearsal@users.noreply.github.com")
            self.git("checkout", "--quiet", "-B", "main")
            added = schemas.publish(self.graph)
            if added:
                self.stand_ins.append(
                    f"the clone's schemas/ gained {len(added)} schema version(s) the registry "
                    "publishes and the live graph does not hold yet (a re-pin seeds them)"
                )
            key = self.work / "keys" / "gate"
            key.parent.mkdir(parents=True, exist_ok=True)
            for stale in (key, key.with_suffix(".pub")):
                stale.unlink(missing_ok=True)
            made = subprocess.run(
                [
                    "ssh-keygen",
                    "-q",
                    "-t",
                    "ed25519",
                    "-N",
                    "",
                    "-C",
                    "opn-rehearsal",
                    "-f",
                    str(key),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if made.returncode != 0:
                raise StepError(f"ssh-keygen failed: {made.stderr.strip()[-300:]}")
            self.key = key
            (self.graph / "keys").mkdir(exist_ok=True)
            shutil.copyfile(key.with_suffix(".pub"), self.graph / "keys" / "gate.pub")
            self.stand_ins.append(
                "keys/gate.pub in the clone is a key generated in this run, and that key signs "
                "(the real gate key is a secret of the graph repository)"
            )
            self.commit_main("rehearsal: the clone stands in for a graph after its re-pin")
            return {"schemas_published": added, "network_commit": self.network_commit}

        self.step("prepare the clone", body)

    def spec_template(self) -> Path:
        """The gate-spec the new target inherits: the graph's own settings, with the three pins
        only a re-pin and the real cache could supply replaced by what this run has."""
        source = self.path("spec_from")
        if source is None:
            like = str(self.inputs.get("spec_like") or "")
            candidates = [self.graph / "targets" / like / "gate-spec.json"] if like else []
            candidates += sorted((self.graph / "targets").glob("*/gate-spec.json"))
            source = next(p for p in candidates if p.is_file())
        spec = json.loads(source.read_text(encoding="utf-8"))
        spec["network_commit"] = self.network_commit
        if self.sandbox:
            spec["devcontainer_ref"] = None
        if self.cache is not None:
            spec["olean_cache_url"] = self.cache.url
        out = self.work / "gate-spec.template.json"
        out.write_text(json.dumps(spec, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return out

    def vendor(self) -> None:  # noqa: PLR0915 — the refusal, then the placeholder, in order
        """The import staged from its sources; shown refused with no grant, where the plan's
        sources state no licence, before the placeholder is put in."""
        plan_path = self.path("plan")
        if self.staged_import is not None or plan_path is None:
            if self.staged_import is None:
                self.skip("vendor the import", "rehearsal.yaml names no vendoring plan")
                return
            self.import_dir = self.staged_import
            record = yaml.safe_load((self.import_dir / "import.yaml").read_text(encoding="utf-8"))
            self.import_name = str(record["name"])
            self.rows.append(Row("vendor the import", PASS, 0.0, {"staged_by": "the caller"}))
            return
        plan = vendor_import.load_plan(plan_path)
        if self.options is not None:
            # The record's one options map, as this run is asked to try it (F35-Q31).
            plan["options"] = dict(self.options)
        self.import_name = str(plan["name"])
        unlicensed = [
            str(s["id"]) for s in plan["sources"] if not s.get("licence") and not s.get("grant")
        ]
        checkouts: dict[str, Path] = {}

        def fetch() -> dict[str, Any]:
            area = self.work / "checkouts"
            if area.exists():
                shutil.rmtree(area)
            area.mkdir(parents=True)
            for source in plan["sources"]:
                sid = str(source["id"])
                checkouts[sid] = vendor_import.clone(
                    str(source["url"]),
                    str(source["commit"]),
                    area / sid,
                    vendor_import.sparse_patterns(plan, source),
                )
            return {"sources": {str(s["id"]): str(s["commit"]) for s in plan["sources"]}}

        if not self.step("fetch the sources at their pinned commits", fetch):
            self.skip("vendor the import", "the sources were not fetched")
            return

        def staged(doc: dict[str, Any], out: Path) -> Any:
            if out.exists():
                shutil.rmtree(out)
            return vendor_import.stage(doc, checkouts, out, date=time.strftime("%Y-%m-%d"))

        if unlicensed:

            def refused() -> dict[str, Any]:
                bare = staged(plan, self.work / "staged-no-grant")
                codes = sorted({p["code"] for p in bare.problems})
                if codes != ["import-unlicensed"]:
                    raise StepError(
                        "the import with no grant is not refused as unlicensed and nothing else",
                        {"problems": bare.problems},
                    )
                # The intake refuses to name it, and the import mode refuses its pull request.
                self.import_dir = bare.directory
                intake = self.intake_command(dry=True)
                if intake.code == 0 or "import-unlicensed" not in (intake.out + intake.err):
                    raise StepError(
                        "intake import-proof took an import its own mode refuses",
                        {"exit": intake.code, "stderr": _tail(intake.err)},
                    )
                self.git("checkout", "--quiet", "--force", "main")
                self.git("clean", "-fdq")
                self.bare_import = bare.directory
                return {"unlicensed_sources": unlicensed, "vendor_problems": codes}

            self.step("with no grant the import is refused: import-unlicensed", refused)
            self.import_dir = None
            if not self.placeholder_grant:
                self.skip(
                    "vendor the import",
                    "a source states no licence and no grant exists; --placeholder-grant not given",
                )
                return
            plan = copy.deepcopy(plan)
            for source in plan["sources"]:
                if str(source["id"]) in unlicensed:
                    source["grant"] = {
                        "grantor": PLACEHOLDER,
                        "date": time.strftime("%Y-%m-%d"),
                        "licence": "Apache-2.0",
                        "scope": PLACEHOLDER,
                        "kept": PLACEHOLDER,
                    }
            self.stand_ins.append(
                "the import record in the clone carries a placeholder grant for "
                + ", ".join(unlicensed)
                + ": no grant exists, and the same record without it is shown refused"
            )

        def vendored() -> dict[str, Any]:
            done = staged(plan, self.work / "staged")
            if done.problems:
                raise StepError("the staged import would be refused", {"problems": done.problems})
            self.import_dir = done.directory
            report: dict[str, Any] = dict(done.as_dict())
            report.pop("staged", None)
            return report

        self.step("vendor the import", vendored)

    def intake_command(self, *, dry: bool = False) -> Called:
        """``intake import-proof`` as the curator runs it. ``dry`` is the refusal probe: no
        admission is spent on an import that must be refused before any."""
        assert self.import_dir is not None
        record, statement = self.path("record"), self.path("statement")
        witness = self.path("witness")
        assert record is not None and statement is not None and witness is not None
        staging = self.work / ("staging-dry" if dry else "staging")
        if staging.exists():
            shutil.rmtree(staging)
        argv = [
            "intake",
            "import-proof",
            self.target,
            "--graph",
            str(self.graph),
            "--from",
            str(record),
            "--statement",
            str(statement),
            "--witness",
            str(witness),
            "--root-id",
            self.root,
            "--import",
            str(self.import_dir),
            "--spec",
            str(self.spec_template()),
            "--author",
            self.curator,
            "--staging",
            str(staging),
            "--out",
            str(self.work / "intake-out"),
        ]
        for key, flag in (("hazards", "--hazards"), ("defs", "--defs")):
            found = self.path(key)
            if found is not None:
                argv += [flag, str(found)]
        if self.inputs.get("memory_mib"):
            argv += ["--memory-mib", str(self.inputs["memory_mib"])]
        for node in self.inputs.get("nodes") or []:
            argv += ["--node", str((self.inputs_dir / str(node)).resolve())]
        if dry or self.no_toolchain:
            argv.append("--no-toolchain")
        elif self.sandbox:
            argv += ["--sandbox", *self.sandbox_args()]
        return self.opn(*argv)

    def intake(self) -> PullRequest | None:
        answer: dict[str, Any] = {}

        def change() -> None:
            called = self.intake_command()
            answer.update(called.doc)
            if called.code != 0 or not called.doc.get("ok"):
                raise StepError(
                    "intake import-proof refused",
                    {"exit": called.code, "answer": called.doc, "stderr": _tail(called.err)},
                )

        opened: list[PullRequest] = []

        def body() -> dict[str, Any]:
            pr = self.open_pr(
                f"intake/{self.target}", f"intake: list {self.target} (imported)", change
            )
            opened.append(pr)
            self.plan = list(answer.get("pull_requests") or [])
            for node in answer.get("nodes") or []:
                self.staged_nodes[str(node["node"])] = Path(str(node["staged"]))
            doc = self.expect_mode(pr, "intake")
            return {
                "admission": answer.get("admission"),
                "admission_real": not self.no_toolchain,
                "plan": [f"{p['order']}. {p['pull_request']} ({p['mode']})" for p in self.plan],
                "needs_review": doc.get("needs_review"),
                "written": len(answer.get("written") or []),
            }

        if not self.step("intake import-proof, classified as an intake", body) or not opened:
            return None
        pr = opened[0]
        self.step("merge the intake", lambda: {"merge": self.merge(pr), "pr": pr.number})
        self.render("the intake")
        return pr

    def import_pr(self) -> None:
        assert self.import_dir is not None
        dest = self.graph / "targets" / self.target / "imports" / self.import_name
        opened: list[PullRequest] = []
        bare = self.bare_import

        def refused() -> dict[str, Any]:
            pr = self.open_pr(
                f"import/{self.import_name}-no-grant",
                f"import: {self.target}/{self.import_name} (no grant)",
                lambda: void(shutil.copytree(str(bare), dest)),
            )
            called = self.classify(pr.base, pr.head)
            codes = sorted({str(p.get("code")) for p in called.doc.get("problems") or []})
            self.git("branch", "--quiet", "-D", pr.branch)
            if called.code == 0 or codes != ["import-unlicensed"]:
                raise StepError(
                    "the gate did not refuse the unlicensed import as import-unlicensed alone",
                    {"exit": called.code, "mode": called.doc.get("mode"), "codes": codes},
                )
            return {"mode": called.doc.get("mode"), "refused": codes}

        if bare is not None:
            self.step(
                "the import pull request with no grant is refused: import-unlicensed", refused
            )

        def body() -> dict[str, Any]:
            pr = self.open_pr(
                f"import/{self.import_name}",
                f"import: {self.target}/{self.import_name}",
                lambda: void(shutil.copytree(str(self.import_dir), dest)),
            )
            opened.append(pr)
            doc = self.expect_mode(pr, "import")
            return {"needs_review": doc.get("needs_review"), "needs_gate": doc.get("needs_gate")}

        if self.step("the import pull request, classified in mode import", body):
            pr = opened[0]
            self.step("merge the import", lambda: {"merge": self.merge(pr), "pr": pr.number})
            self.render("the import")

    def build(self) -> None:
        directory = self.graph / "targets" / self.target / "imports" / self.import_name
        out = self.work / "import-build"
        report: dict[str, Any] = {}

        def body() -> dict[str, Any]:
            argv = [
                "import-build",
                "--graph",
                str(self.graph),
                "--target",
                self.target,
                "--name",
                self.import_name,
                "--commit",
                "HEAD",
                "--out",
                str(out),
            ]
            for flag in ("wallclock_s", "memory_mib", "cpu"):
                value = (self.inputs.get("build_caps") or {}).get(flag)
                if value is not None:
                    argv += [f"--{flag.replace('_', '-')}", str(value)]
            if self.sandbox:
                argv += ["--sandbox", *self.sandbox_args()]
            called = self.opn(*argv, env={"OPN_RUNNER": "hosted" if self.sandbox else None})
            report.update(called.doc)
            if called.code != 0 or not called.doc.get("ok"):
                raise StepError(
                    "the import build refused",
                    {"exit": called.code, "answer": called.doc, "stderr": _tail(called.err)},
                )
            kept = {k: v for k, v in called.doc.items() if k != "cache"}
            kept["cache"] = {
                k: v for k, v in (called.doc.get("cache") or {}).items() if k != "directory"
            }
            index = json.loads((directory / "declarations.json").read_text(encoding="utf-8"))
            rows = index["declarations"]
            kinds: dict[str, int] = {}
            for row in rows:
                kinds[row["kind"]] = kinds.get(row["kind"], 0) + 1
            record = import_build.load_record(directory)
            entries = [
                {"name": r["name"], "module": r["module"], "lines": r["lines"], "kind": r["kind"]}
                for r in rows
                if r["name"] in record["entry_theorems"]
            ]
            kept["index"] = {
                "declarations": len(rows),
                "by_kind": dict(sorted(kinds.items())),
                "entry_theorems": entries,
                "bytes": (directory / "declarations.json").stat().st_size,
            }
            return kept

        if not self.step("import-build: build, replay, judge, index", body):
            return

        def sign() -> dict[str, Any]:
            assert self.key is not None
            record = directory / "attestation.json"
            called = self.opn(
                "sign",
                "--attestation",
                str(record),
                "--public-key",
                str(self.graph / "keys" / "gate.pub"),
                "--out",
                str(record),
                env={"OPN_GATE_SIGNING_KEY": self.key.read_text(encoding="utf-8")},
            )
            if called.code != 0:
                raise StepError(
                    "the import attestation was not signed", {"stderr": _tail(called.err)}
                )
            status = self.git("status", "--porcelain", "--untracked-files=all")
            changed = sorted(line[3:] for line in status.splitlines())
            base = f"targets/{self.target}/imports/{self.import_name}"
            expected = [f"{base}/attestation.json", f"{base}/declarations.json"]
            if changed != expected:
                raise StepError(
                    "the build left more in the checkout than its two records",
                    {"changed": changed[:20]},
                )
            head = self.git("rev-parse", "HEAD")
            self.commit_main(f"import: {self.target}/{self.import_name} attested at {head[:12]}")
            return {"key_id": called.doc.get("key_id"), "committed": expected}

        self.step("sign the import attestation and commit the two records", sign)

        def publish() -> dict[str, Any]:
            prefix = str((report.get("cache") or {}).get("prefix") or "")
            if self.cache is None:
                raise StepError("no cache server in this run")
            names = self.cache.publish(out / "cache", prefix)
            return {"objects": names, "url": self.cache.url}

        if self.cache is not None:
            self.step("publish the oleans to the rehearsal's cache", publish)
        self.render("the import build")

    def nodes(self) -> None:
        for node_id, staged in self.staged_nodes.items():
            self.node(node_id, staged)

    def node(self, node_id: str, staged: Path) -> None:
        opened: list[PullRequest] = []

        def body() -> dict[str, Any]:
            dest = self.graph / "targets" / self.target / "nodes" / node_id
            pr = self.open_pr(
                f"propose/{node_id}",
                f"propose: {node_id}",
                lambda: void(shutil.copytree(str(staged), dest)),
            )
            opened.append(pr)
            doc = self.expect_mode(pr, "proposal")
            out: dict[str, Any] = {"needs_admission": doc.get("needs_admission")}
            if doc.get("needs_admission"):
                if self.no_toolchain:
                    raise StepError("admission needs a toolchain and this run has none")
                out["admission"] = self.admit(pr, str(doc.get("admit") or node_id))
            return out

        if not self.step(f"node {node_id}: a proposal, admitted", body):
            return
        pr = opened[0]

        def merged() -> dict[str, Any]:
            return {"merge": self.merge(pr), "pr": pr.number, "ledger": self.credit(pr)}

        self.step(f"merge node {node_id}", merged)
        self.render(f"node {node_id}")

    def admit(self, pr: PullRequest, node_id: str) -> dict[str, Any]:
        """Admission of a proposed node on the pull request's head, as gate.yml runs it."""
        self.git("checkout", "--quiet", pr.branch)
        try:
            argv = [
                "admit",
                str(self.graph / "targets" / self.target / "nodes" / node_id),
                "--out",
                str(self.work / f"admit-{node_id}"),
            ]
            if self.sandbox:
                argv += ["--sandbox", *self.sandbox_args()]
            called = self.opn(*argv)
        finally:
            self.git("checkout", "--quiet", "--force", "main")
        if called.code != 0:
            raise StepError(
                f"admission refused {node_id}",
                {"answer": called.doc, "stderr": _tail(called.err)},
            )
        return {
            k: called.doc.get(k) for k in ("admitted", "first_failing_check") if k in called.doc
        }

    def proofs(self) -> None:
        for spec in self.inputs.get("proofs") or []:
            self.proof(spec)

    def precheck(self, node_id: str, out: Path) -> dict[str, Any]:
        """``pregate`` on the proof as the curator's own machine runs it: in the devcontainer
        image where there is one (it holds the pinned Mathlib; the import's oleans come from
        the cache), in this process otherwise. Answers the attestation it wrote."""
        out.mkdir(parents=True, exist_ok=True)
        argv = ["pregate", "--graph", str(self.graph), "--node", node_id]
        argv += ["--target", self.target, "--base", "main", "--out", str(out)]
        if self.sandbox and self.image:
            out.chmod(0o777)
            bundle = str(self.cache.bundle) if self.cache is not None else ""
            script = (
                "git config --global --add safe.directory '*' && "
                f"cd {CONTAINER_NETWORK} && "
                "uv run --frozen --project . python -m opn_gate.cli " + " ".join(argv)
            )
            command = ["docker", "run", "--rm", "--network", "host"]
            command += ["-v", f"{self.graph}:{self.graph}:ro", "-v", f"{out}:{out}"]
            command += ["-e", f"PYTHONPATH={CONTAINER_NETWORK}/gate"]
            if bundle:
                command += ["-v", f"{bundle}:{bundle}:ro", "-e", f"SSL_CERT_FILE={bundle}"]
            command += [str(self.image), "bash", "-c", script]
            done = subprocess.run(command, capture_output=True, text=True, check=False)
            code, err = done.returncode, done.stderr
            sys.stderr.write(_tail(done.stderr))
        else:
            called = self.opn(*argv)
            code, err = called.code, called.err
        attestation = out / "attestation.json"
        verdict = out / "verdict.json"
        if code != 0 or not attestation.is_file():
            said = json.loads(verdict.read_text(encoding="utf-8")) if verdict.is_file() else None
            raise StepError(
                f"pregate did not pass on {node_id}",
                {"exit": code, "verdict": said, "stderr": _tail(err)},
            )
        return dict(json.loads(attestation.read_text(encoding="utf-8")))

    def proof(self, spec: dict[str, Any]) -> None:  # noqa: PLR0915 — one act of the flow each
        node_id = str(spec["node"])
        number = f"proof {node_id}"
        opened: list[PullRequest] = []
        body_file = self.work / f"pr-body-{node_id}.md"
        is_root = node_id == self.root

        def write() -> None:
            argv = ["intake", "import-proof-file", self.target, "--graph", str(self.graph)]
            argv += ["--node", node_id, "--theorem", str(spec["theorem"])]
            if spec.get("term_file"):
                term = (self.inputs_dir / str(spec["term_file"])).read_text(encoding="utf-8")
                argv += ["--term", term]
            elif spec.get("term"):
                argv += ["--term", str(spec["term"])]
            for module in spec.get("modules") or []:
                argv += ["--module", str(module)]
            called = self.opn(*argv)
            if called.code != 0:
                raise StepError(
                    "intake import-proof-file refused",
                    {"answer": called.doc, "stderr": _tail(called.err)},
                )

        def submit() -> dict[str, Any]:
            pr = self.open_pr(f"submit/{node_id}", f"proof: {node_id}", write)
            opened.append(pr)
            doc = self.expect_mode(pr, "proof")
            if not doc.get("needs_gate"):
                raise StepError("the proof's classification asks for no gate run", {"doc": doc})
            return {"node": doc.get("node"), "review_kind": doc.get("review_kind")}

        if not self.step(f"{number}: written by import-proof-file, classified as a proof", submit):
            self.skip(f"{number}: precheck", "the proof was not staged")
            self.skip(f"{number}: the authoritative gate", "the proof was not staged")
            self.skip(f"{number}: merged, re-derived, signed", "the proof was not staged")
            return
        pr = opened[0]

        def prechecked() -> dict[str, Any]:
            self.git("checkout", "--quiet", pr.branch)
            try:
                attestation = self.precheck(node_id, self.work / f"pregate-{node_id}")
            finally:
                self.git("checkout", "--quiet", "--force", "main")
            body_file.write_text(
                f"Rehearsal: proof of {node_id}.\n\n{bounce.render_block(attestation)}\n",
                encoding="utf-8",
            )
            return {
                "verdict": attestation.get("verdict"),
                "steps": [(s["step"], s["result"]) for s in attestation.get("steps") or []],
                "runner": attestation.get("runner"),
            }

        if not self.step(f"{number}: precheck", prechecked):
            self.skip(f"{number}: the authoritative gate", "no precheck block to attach")
            self.skip(f"{number}: merged, re-derived, signed", "the gate did not run")
            return

        def gated() -> dict[str, Any]:
            called = self.opn(
                "gate",
                "--graph",
                str(self.graph),
                "--base",
                pr.base,
                "--head",
                pr.head,
                "--target",
                self.target,
                "--node",
                node_id,
                "--pr-body-file",
                str(body_file),
                "--out",
                str(self.work / f"gate-{node_id}"),
                *self.sandbox_args(),
                env={"OPN_RUNNER": "hosted"},
            )
            return self.verdict_of(called, "the gate")

        if not self.step(f"{number}: the authoritative gate", gated):
            self.skip(f"{number}: merged, re-derived, signed", "the gate did not pass")
            return

        def merged() -> dict[str, Any]:
            assert self.key is not None
            self.merge(pr)
            doc = self.classify(f"{pr.merge}^", str(pr.merge)).doc
            kind = str(doc.get("review_kind") or "")
            argv = ["postmerge", "--graph", str(self.graph), "--commit", str(pr.merge)]
            argv += ["--pr", str(pr.number), "--pr-body-file", str(body_file)]
            argv += ["--author", self.curator, "--target", self.target, "--node", node_id]
            out = self.work / f"postmerge-{node_id}"
            argv += ["--out", str(out), *self.sandbox_args()]
            review: dict[str, Any] = {"asked_by_the_gate": kind or "a review", "is_root": is_root}
            if kind in ("certificate", "provenance"):
                argv += ["--review-kind", kind, "--review-reference", str(doc["review_reference"])]
            elif kind in ("intermediate", "calibration", "tutorial"):
                argv += ["--review-kind", kind]
            else:
                # D-4 step 9: a proof that settles the root of a target with no certificate
                # waits for a non-author approving review. Nobody reviews a rehearsal.
                argv += ["--review-kind", "pr-approval", "--reviewer", self.reviewer]
                review["simulated_reviewer"] = self.reviewer
                self.stand_ins.append(
                    f"the proof of {node_id} was recorded with a simulated approving review by "
                    f"{self.reviewer!r}: step 9 asks a non-author's approval, or the root's "
                    "fidelity certificate, before this merge"
                )
            called = self.opn(*argv, env={"OPN_RUNNER": "hosted"})
            said = self.verdict_of(called, "the re-derivation on the merge commit")
            record = self.graph / "attestations" / f"{pr.number:06d}.json"
            signed = self.opn(
                "sign",
                "--attestation",
                str(out / "attestation.json"),
                "--public-key",
                str(self.graph / "keys" / "gate.pub"),
                "--out",
                str(record),
                env={"OPN_GATE_SIGNING_KEY": self.key.read_text(encoding="utf-8")},
            )
            if signed.code != 0:
                raise StepError("the attestation was not signed", {"stderr": _tail(signed.err)})
            attestation = json.loads(record.read_text(encoding="utf-8"))
            said["imports"] = attestation.get("imports")
            said["review"] = review
            said["attestation"] = record.relative_to(self.graph).as_posix()
            said["merge"] = pr.merge
            return said

        if not self.step(f"{number}: merged, re-derived, signed", merged):
            return
        self.render(number)
        self.step(
            f"{number}: the ledger's line",
            lambda: self.ledger_line(pr),
        )
        self.commit_main(f"gate: #{pr.number} pass")
        if self.inputs.get("reproduce", True):
            self.step(
                f"{number}: reproduce gives an identical verdict",
                lambda: self.reproduce(pr, node_id),
            )

    def ledger_line(self, pr: PullRequest) -> dict[str, Any]:
        """What the merge earned, read back from the ledger file the command wrote: the line,
        and for a proof that rests on an import the authors it names (F35-R7, Q27)."""
        doc = self.credit(pr)
        out: dict[str, Any] = {k: doc.get(k) for k in ("earned", "identity", "line", "reason")}
        written = doc.get("written")
        if not doc.get("earned") or not isinstance(written, str):
            raise StepError("the merged proof earned no ledger line", out)
        ledger_doc = json.loads((self.graph / written).read_text(encoding="utf-8"))
        mine = [e for e in ledger_doc.get("entries") or [] if e.get("merge_commit") == pr.merge]
        out["imported"] = [e.get("imported") for e in mine if e.get("imported")]
        if not out["imported"]:
            raise StepError("the ledger line does not name the import's authors", out)
        return out

    def verdict_of(self, called: Called, what: str) -> dict[str, Any]:
        doc = called.doc
        steps = [(s.get("step"), s.get("result")) for s in doc.get("steps") or []]
        if called.code != 0 or doc.get("verdict") != "pass":
            raise StepError(
                f"{what} did not pass",
                {
                    "exit": called.code,
                    "verdict": doc.get("verdict"),
                    "steps": steps,
                    "diagnostic": doc.get("diagnostic"),
                    "first_failing_step": doc.get("first_failing_step"),
                    "stderr": _tail(called.err),
                },
            )
        return {"verdict": "pass", "steps": steps}

    def reproduce(self, pr: PullRequest, node_id: str) -> dict[str, Any]:
        record = self.graph / "attestations" / f"{pr.number:06d}.json"
        argv = ["reproduce", "--graph", str(self.graph), "--commit", str(pr.merge)]
        argv += ["--node", node_id, "--target", self.target, "--compare", str(record)]
        argv += ["--out", str(self.work / f"reproduce-{node_id}"), *self.sandbox_args()]
        called = self.opn(*argv, env={"OPN_RUNNER": "hosted"})
        compared = next(
            (d for d in reversed(called.docs) if isinstance(d, dict) and "identical" in d), {}
        )
        if not compared.get("identical"):
            raise StepError(
                "the reproduction is not identical to the committed attestation",
                {"exit": called.code, "comparison": compared, "stderr": _tail(called.err)},
            )
        return {"identical": True}

    def final_state(self) -> None:
        def body() -> dict[str, Any]:
            directory = self.graph / "targets" / self.target
            graph_doc = json.loads((directory / "graph.json").read_text(encoding="utf-8"))
            statuses = {str(n["node_id"]): n.get("status") for n in graph_doc["nodes"]}
            index = json.loads((self.graph / "targets" / "index.json").read_text(encoding="utf-8"))
            mine = [t for t in index["targets"] if t["target_id"] == self.target]
            row: dict[str, Any] = mine[0] if mine else {}
            record = yaml.safe_load((directory / "target.yaml").read_text(encoding="utf-8"))
            wanted = [self.root, *self.staged_nodes]
            unproved = [n for n in wanted if statuses.get(n) != "proved"]
            notices = (self.graph / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
            listed = f"## {self.target}: import {self.import_name}" in notices
            out = {
                "statuses": statuses,
                "target_status": row.get("status"),
                "origin": record.get("origin"),
                "notices_list_the_import": listed,
            }
            if unproved or not listed:
                raise StepError("the rendered state is not the one the import should leave", out)
            return out

        self.step("the rendered state: every node proved, the notices written", body)

    def sweep(self) -> None:
        """The post-merge closure sweep (F28-T9) over the new target, as every merge runs it:
        with every node proved by its own proof there is nothing to join, and it must say so."""

        def body() -> dict[str, Any]:
            argv = ["close", "--graph", str(self.graph), "--commit", "HEAD"]
            argv += ["--target", self.target, "--out", str(self.work / "close")]
            called = self.opn(*argv, *self.sandbox_args())
            results = called.doc.get("results")
            wrote = self.git("status", "--porcelain", "--untracked-files=all")
            if called.code != 0 or results or wrote:
                raise StepError(
                    "the closure sweep did something on a target with nothing to close",
                    {"exit": called.code, "results": results, "left": wrote.splitlines()[:10]},
                )
            return {"results": results}

        self.step("the closure sweep finds nothing to join", body)

    def grouping(self) -> None:
        source = self.path("grouping")
        if source is None:
            return
        directory = self.graph / "targets" / self.target
        held: dict[str, str] = {}
        arxiv = self.inputs.get("arxiv")
        if arxiv:

            def fetch() -> dict[str, Any]:
                opened = self.open_pr(
                    f"source/{arxiv}",
                    f"source: {arxiv} held for {self.target}",
                    lambda: self.fetch_arxiv(str(arxiv)),
                )
                self.expect_mode(opened, "source")
                self.merge(opened)
                found = sorted(p.name for p in (directory / "sources").iterdir() if p.is_dir())
                held["sha"] = found[0]
                return {"held": found, "pr": opened.number}

            self.step(f"the paper's source held: arXiv {arxiv}", fetch)

        def check() -> dict[str, Any]:
            doc = yaml.safe_load(source.read_text(encoding="utf-8"))
            doc["target"] = self.target
            # A draft made before the import was vendored may group files the vendoring leaves
            # out (F35-Q30: the closure only). rehearsal.yaml names such groups and the report
            # says they were dropped; nothing else of the draft is touched.
            drop = {str(g) for g in self.inputs.get("grouping_drop") or []}
            known = {str(g.get("id")) for g in doc.get("groups") or []}
            if drop - known:
                raise StepError(
                    "rehearsal.yaml drops a group the draft does not have",
                    {"unknown": sorted(drop - known)},
                )
            doc["groups"] = [g for g in doc.get("groups") or [] if str(g.get("id")) not in drop]
            if held and doc.get("documents"):
                for document in doc["documents"]:
                    if document.get("source"):
                        document["source"] = held["sha"]
            data = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=120).encode()
            digest = schemas.content_hash(data)
            rel = f"targets/{self.target}/groupings/{digest}.yaml"
            problems = groupings.check_record(self.graph, rel, self.target, data)
            by_code: dict[str, int] = {}
            for problem in problems:
                by_code[problem.code] = by_code.get(problem.code, 0) + 1
            unknown = [
                str(p.details.get("member") or p.message)
                for p in problems
                if p.code == "grouping-member-unknown"
            ]
            out = {
                "groups": len(doc.get("groups") or []),
                "dropped_groups": sorted(drop),
                "problems": by_code,
                "members_that_do_not_resolve": unknown,
                "other": [
                    f"{p.code}: {p.message[:300]}"
                    for p in problems
                    if p.code != "grouping-member-unknown"
                ][:40],
            }
            index = groupings.load_index(directory, self.import_name)
            out["index_loaded"] = index is not None
            if problems:
                raise StepError("the drafted grouping does not pass check_record as drafted", out)
            return out

        self.step("the drafted grouping against the real declaration index", check)

    def fetch_arxiv(self, identifier: str) -> None:
        called = self.opn(
            "source",
            "fetch-arxiv",
            identifier,
            "--graph",
            str(self.graph),
            "--target",
            self.target,
            "--curator",
            self.curator,
        )
        if called.code != 0:
            raise StepError(
                "source fetch-arxiv refused",
                {"answer": called.doc, "stderr": _tail(called.err)},
            )

    # -- the whole run ------------------------------------------------------------------------

    def reached(self, stage: str) -> bool:
        return self.until is None or STAGES.index(stage) <= STAGES.index(self.until)

    def run(self) -> dict[str, Any]:  # noqa: PLR0912 — one branch per stage and its gate
        self.prepare()
        self.vendor()
        if self.import_dir is None:
            for name in ("intake import-proof", "the import pull request", "import-build"):
                self.skip(name, "no import was staged")
            return self.report()
        if self.reached("intake"):
            self.intake()
        if self.reached("import") and self.passed("merge the intake"):
            self.import_pr()
        elif self.reached("import"):
            self.skip("the import pull request", "the intake did not merge")
        if self.reached("build"):
            if self.passed("merge the import") and not self.no_toolchain:
                self.build()
            else:
                self.skip("import-build", "the import did not merge, or the run has no toolchain")
        attested = self.passed("sign the import attestation and commit the two records")
        if self.reached("nodes"):
            if self.passed("merge the intake") and not self.no_toolchain:
                self.nodes()
            elif self.staged_nodes:
                self.skip(
                    "the further nodes", "the intake did not merge, or the run has no toolchain"
                )
        if self.reached("proofs"):
            if attested:
                self.proofs()
                self.final_state()
                self.sweep()
            else:
                self.skip("the proofs", "the import is not attested")
        if self.reached("grouping") and self.path("grouping") is not None:
            if attested:
                self.grouping()
            else:
                self.skip(
                    "the drafted grouping", "no declaration index: the import is not attested"
                )
        return self.report()

    def report(self) -> dict[str, Any]:
        counts = {s: sum(1 for r in self.rows if r.status == s) for s in (PASS, FAIL, SKIP)}
        ready = counts[FAIL] == 0 and counts[SKIP] == 0 and self.until is None
        # The grouping is commentary drafted before any index existed; whether it resolves is
        # a finding about the draft, told apart from whether the import itself went through.
        own = [r for r in self.rows if not r.name.startswith(COMMENTARY)]
        return {
            "ready": ready,
            "verdict": "READY" if ready else "NOT READY",
            "import_ready": self.until is None and bool(own) and all(r.status == PASS for r in own),
            "counts": counts,
            "until": self.until,
            "target": self.target,
            "import": self.import_name,
            "network_commit": self.network_commit,
            "sandboxed": self.sandbox,
            "image": self.image,
            "options_tried": self.options,
            "stand_ins": self.stand_ins,
            "steps": [r.as_dict() for r in self.rows],
        }


def void(_value: object) -> None:
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--inputs", required=True, type=Path, help="holds rehearsal.yaml")
    parser.add_argument("--graph", required=True, type=Path, help="a throwaway clone of a graph")
    parser.add_argument("--work", required=True, type=Path, help="scratch; the report goes here")
    parser.add_argument("--sandbox", action="store_true", help="run Lean in the image, as CI must")
    parser.add_argument("--image", help="the image tag every sandboxed call uses")
    parser.add_argument("--cache-port", type=int, help="serve the rehearsal's olean cache here")
    parser.add_argument(
        "--placeholder-grant",
        action="store_true",
        help="after showing the refusal, give an unlicensed source a placeholder grant",
    )
    parser.add_argument("--staged-import", type=Path, help="an import already staged; no vendoring")
    parser.add_argument(
        "--no-toolchain", action="store_true", help="classification only (a laptop)"
    )
    parser.add_argument("--until", choices=STAGES, help="stop after this stage (never READY)")
    parser.add_argument(
        "--options",
        help="a JSON object: the Lean options the import record names, in place of the plan's",
    )
    args = parser.parse_args(argv)
    # Before any gate command configures logging: the gate's own lines (the import build's
    # phase timings among them) go to this process's stderr with the time, and not into the
    # buffer of whichever command happened to run first.
    logging.basicConfig(
        level=os.environ.get("OPN_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%SZ",
        stream=sys.stderr,
    )
    logging.Formatter.converter = time.gmtime
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    cache: CacheServer | None = None
    environment: dict[str, str | None] = {}
    if args.cache_port:
        cache = CacheServer(work / "served", work / "tls", args.cache_port)
        cache.start()
        environment["SSL_CERT_FILE"] = str(cache.bundle)
    try:
        with _environment(environment):
            rehearsal = Rehearsal(
                args.inputs.resolve(),
                args.graph,
                work,
                sandbox=args.sandbox,
                image=args.image,
                cache=cache,
                placeholder_grant=args.placeholder_grant,
                staged_import=args.staged_import.resolve() if args.staged_import else None,
                no_toolchain=args.no_toolchain,
                until=args.until,
                options=json.loads(args.options) if args.options else None,
            )
            report = rehearsal.run()
    finally:
        if cache is not None:
            cache.stop()
    (work / "report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    sys.stdout.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    return 0 if report["ready"] else 1


if __name__ == "__main__":
    sys.exit(main())
