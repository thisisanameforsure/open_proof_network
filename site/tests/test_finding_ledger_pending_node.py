"""A ledger entry can name a node the products do not list yet, and the site still renders.

The post-merge job commits a merge's record first (its holes and its ledger line) and the products
in a later ``gate: render`` commit, and it asks the site to deploy the first of the two. On
2026-12-27 four such deploys were refused: the Contributors page linked each new hole's page and
the products of that commit held no such node, so no page was written for it.
"""

from __future__ import annotations

from pathlib import Path

import fixture
from test_f34_contributors import REPO, entry, write_ledger

from opn_site import model, render

PENDING = "propositional--h9"


def test_an_entry_for_a_node_not_in_the_products_is_named_and_not_linked(tmp_path: Path) -> None:
    root = fixture.build(tmp_path)
    known = next(iter(model.load_site(root, fixture.COMMIT).targets["propositional"].nodes))
    write_ledger(
        root,
        "ada",
        [
            entry("propositional", known, "2026-12-26T12:00:00Z"),
            entry("propositional", PENDING, "2026-12-27T12:00:00Z"),
        ],
    )
    # the record holds the hole's directory; the products, written before it, do not list it
    hole = root / "targets" / "propositional" / "nodes" / PENDING
    hole.mkdir()
    (hole / "META.yaml").write_text("id: propositional--h9\n", encoding="utf-8")
    page = render.render_site(model.load_site(root, fixture.COMMIT), repo_url=REPO)[
        "contributors/index.html"
    ]
    assert PENDING in page
    assert f'href="/nodes/propositional/{PENDING}/"' not in page
    assert f'href="/nodes/propositional/{known}/"' in page
