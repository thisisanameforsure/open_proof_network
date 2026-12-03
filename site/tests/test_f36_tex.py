"""F36-T4: the static TeX-to-HTML converter (``opn_site.tex``).

The site never runs TeX (D-37): a held source is read by a small converter that knows the
constructs of engineering/evidence/F36-design/design-notes.md and refuses every other by name, so
no text of a paper is ever dropped or guessed at. Mathematics is left for the vendored KaTeX, one
``.math`` element per formula. Every fixture here is made up for the test.
"""

from __future__ import annotations

import re
from html import unescape
from html.parser import HTMLParser

import pytest

from opn_site import tex

FORMULA = re.compile(r'<span class="math[^"]*"[^>]*>(.*?)</span>', re.S)
PREAMBLE = r"""\title{Widgets of graphs; a test}
\author{Ann Author \thanks{ Supported by nobody}\\
   Department of Tests\\
   Nowhere}
\date{}
\documentstyle [11pt]{article}
% a comment with \unknownthing in it
\newtheorem{theo}{Theorem}[section]
\newtheorem{lemma}[theo]{Lemma}
\renewcommand{\baselinestretch}{1.5}
\begin{document}
"""

BODY = r"""\maketitle
\setcounter{page}{0}
\begin{abstract}
The {\em widget number} of $G$ is small.
\end{abstract}
\newpage
\section{Introduction}

A graph is {\em $k$-fine} if Erd\H{o}s, H\"aggkvist, Bollob\'as and Y{\i}ld say ``so''; see
\cite{Al} and \cite{Al,Bo1}. It holds~always. % not text
Still the same paragraph.

\begin{theo}[\cite{Bo1}*{Corollary~2.1}]
\label{t11}
For every $z \geq 7$
$$
q_1 x \sin z \geq wd(W_{z*x}).
$$
\end{theo}
\section{The bound}
\begin{lemma}
\label{l1}
A family ${\cal F}$ with ${a \choose b}$ members.
\end{lemma}
{\bf Proof}\,
By Theorem \ref{t11} and \Cref{l1} we have
\begin{equation}
\label{e1}
x << y~~for~~all
\end{equation}
so (\ref{e1}) holds.  $\Box$

\noindent
{\bf Part A:}\, $u < w$.
\[ a = b \]
\begin{align*}
a &= b, \\
c &= d.
\end{align*}

\begin{thebibliography}{99}
\bibitem{Al} T. Esterson, {\em On widgets}, 1901.

\bibitem{Bo1} U. M\'adeup,
{\bf Plain Widgets}, 1902.
\end{thebibliography}
\end{document}
Text after the end is not the paper.
"""
SOURCE = PREAMBLE + BODY


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.out: list[str] = []
        self.stack: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "br":
            self.stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        assert self.stack and self.stack.pop() == tag, f"unbalanced {tag}"

    def handle_data(self, data: str) -> None:
        self.out.append(data)


def words(html: str) -> str:
    p = _Text()
    p.feed(html)
    assert p.stack == []
    return " ".join("".join(p.out).split())


def body_of(paper: tex.Paper) -> str:
    return "".join(b.html for b in paper.blocks)


def doc(body: str, preamble: str = "") -> str:
    return (
        "\\documentclass{amsart}\n" + preamble + "\\begin{document}\n" + body + "\n\\end{document}"
    )


def one(body: str, preamble: str = "") -> str:
    """The HTML of a one-fragment paper."""
    return body_of(tex.convert(doc(body, preamble)))


@pytest.fixture(scope="module")
def paper() -> tex.Paper:
    return tex.convert(SOURCE)


def find(paper: tex.Paper, kind: str) -> list[tex.Block]:
    return [b for b in paper.blocks if b.kind == kind]


# --- the document ---------------------------------------------------------------------------------


def test_the_title_block_is_the_source_s_own(paper: tex.Paper) -> None:
    said = words(paper.front)
    assert "Widgets of graphs; a test" in said
    assert "Ann Author" in said and "Department of Tests" in said and "Nowhere" in said
    assert "Supported by nobody" in said


def test_the_blocks_in_order_with_their_source_lines(paper: tex.Paper) -> None:
    assert [b.kind for b in paper.blocks] == [
        "abstract", "section", "para", "statement", "section", "statement", "para", "para",
        "bibliography",
    ]  # fmt: skip
    lines = SOURCE.split("\n")
    for b in paper.blocks:
        assert 1 <= b.first <= b.last <= len(lines)
    theorem = find(paper, "statement")[0]
    assert lines[theorem.first - 1].startswith("\\begin{theo}")
    assert lines[theorem.last - 1] == "\\end{theo}"
    last = find(paper, "para")[-1]
    assert lines[last.first - 1] == "\\noindent"
    assert lines[last.last - 1] == "\\end{align*}"


def test_statements_take_the_numbers_tex_prints(paper: tex.Paper) -> None:
    theorem, lemma = find(paper, "statement")
    assert (theorem.name, theorem.label) == ("Theorem 1.1", "t11")
    assert (lemma.name, lemma.label) == ("Lemma 2.1", "l1")
    assert paper.names["t11"] == "Theorem 1.1" and paper.names["e1"] == "(1)"
    said = words(body_of(paper))
    assert "By Theorem 1.1 and Lemma 2.1 we have" in said and "so (1) holds" in said
    assert "Corollary\u00a02.1" in words(theorem.html).replace(" 2.1", "\u00a02.1")


def test_unnumbered_statements_and_one_shared_counter() -> None:
    p = tex.convert(
        doc(
            "\\begin{q}Why?\\end{q}\n\\begin{thm}A.\\end{thm}\n\\begin{lem}B.\\end{lem}",
            "\\newtheorem*{q}{Question}\n\\theoremstyle{plain}\n\\newtheorem{thm}{Theorem}%[section]\n"
            "\\newtheorem{lem}[thm]{Lemma}\n",
        )
    )
    assert [b.name for b in p.blocks] == ["Question", "Theorem 1", "Lemma 2"]


def test_equations_number_by_section_when_the_preamble_says_so() -> None:
    body = "\\section{A}\nx\n\\begin{equation}\\label{e}a\\end{equation}\nsee \\ref{e}."
    html = one(body, "\\numberwithin{equation}{section}\n")
    assert "\\tag{1.1}" in html and "see 1.1." in words(html)


def test_comments_are_not_text_and_do_not_move_lines_or_end_paragraphs(paper: tex.Paper) -> None:
    said = words(body_of(paper))
    assert "not text" not in said and "unknownthing" not in said
    intro = find(paper, "para")[0]
    assert "always. Still the same paragraph." in words(intro.html)
    html = one("one\n% a whole comment line\ntwo 5\\% off")
    assert html.count("<p") == 1 and "one two 5% off" in words(html)
    assert one("one % c\n\ntwo").count("<p") == 2


def test_nothing_after_the_document_s_end(paper: tex.Paper) -> None:
    assert "not the paper" not in body_of(paper)


# --- words ----------------------------------------------------------------------------------------


def test_inline_text(paper: tex.Paper) -> None:
    html = body_of(paper)
    said = words(html)
    assert "Erd\u0151s, H\u00e4ggkvist, Bollob\u00e1s and Y\u0131ld" in said
    assert "\u201cso\u201d" in said
    assert "holds\u00a0always" in unescape(html)
    assert "<strong>Proof</strong>" in html and "<strong>Part A:</strong>" in html
    assert re.search(r'<em><span class="math">\$k\$</span>-fine</em>', html)


@pytest.mark.parametrize(
    ("source", "shown"),
    [
        (r"a\&b \# \_ \{c\} \$5", "a&b # _ {c} $5"),
        (r"1--2 --- `x'", "1\u20132 \u2014 \u2018x\u2019"),
        (r"\emph{x} \textbf{y} \mbox{z z}", "x y z z"),
        (r"caf\'{e} \v{c}ech \c{c}a \'\i", "caf\u00e9 \u010dech \u00e7a \u00ed"),
        (r"a\ldots b\ c", "a\u2026b c"),
    ],
)
def test_symbols(source: str, shown: str) -> None:
    assert words(one(source)) == shown


def test_a_literal_dollar_is_never_read_as_mathematics() -> None:
    """``\\$`` in words stays outside every ``.math`` element, which is all KaTeX looks in."""
    html = one(r"It costs \$5 and \$6, with $x$.")
    assert re.findall(r'<span class="math[^"]*">(.*?)</span>', html) == ["$x$"]


def test_citations_are_numbered_and_link_the_bibliography(paper: tex.Paper) -> None:
    html = body_of(paper)
    said = words(html)
    assert "see [1] and [1, 2]." in said
    hrefs = set(re.findall(r'class="cite" href="#([^"]+)"', html))
    assert hrefs and all(f'id="{h}"' in html for h in hrefs)
    refs = find(paper, "bibliography")[0]
    assert "T. Esterson, On widgets, 1901." in words(refs.html)
    assert "[2]" in words(refs.html)


def test_every_reference_links_an_id_of_the_page(paper: tex.Paper) -> None:
    html = body_of(paper)
    ids = re.findall(r'\bid="([^"]+)"', html)
    assert len(ids) == len(set(ids))
    for h in re.findall(r'href="#([^"]+)"', html):
        assert h in ids, h
    assert all(i.startswith("tex-") for i in ids)


def test_a_bbl_of_amsrefs_is_the_bibliography() -> None:
    bbl = r"""% \bib is defined by amsrefs
\begin{bibdiv}
\begin{biblist}

\bib{erd}{inproceedings}{
      author={Erd\H{o}s, P.},
       title={Some {P}roblems},
        date={1986},
   booktitle={Proceedings, ({B}oca, 1986)},
      volume={54},
       pages={225\ndash 244},
      review={\MR{885283}},
}

\bib{two}{article}{
      author={Goldston, Daniel~A.},
      author={Y{\i}ld{\i}r{\i}m, Cem~Y.},
       title={Small gaps},
        date={2011},
     journal={IMRN},
      number={7},
}
\end{biblist}
\end{bibdiv}
"""
    p = tex.convert(doc("See \\cite{two}*{Corollary 2}.\n\n\\bibliography{refs}"), bbl=bbl)
    said = words(body_of(p))
    assert "See [2, Corollary 2]." in said
    assert "P. Erd\u0151s" in said and "Some Problems" in said and "225\u2013244" in said
    assert "Daniel\u00a0A. Goldston and Cem\u00a0Y. Y\u0131ld\u0131r\u0131m" in unescape(
        body_of(p)
    ).replace("<em>", "")


def test_a_bbl_of_bibtex_is_the_bibliography() -> None:
    bbl = "\\begin{thebibliography}{1}\n\\bibitem{a}\nA. Uthor. {\\em T}. 1999.\n"
    bbl += "\\end{thebibliography}"
    p = tex.convert(doc("\\cite{a}\n\\bibliographystyle{plain}\n\\bibliography{r}"), bbl=bbl)
    assert "A. Uthor. T. 1999." in words(body_of(p))


# --- mathematics ----------------------------------------------------------------------------------


def test_each_formula_is_its_own_math_element(paper: tex.Paper) -> None:
    """The existing mechanism: ``math.js`` renders inside ``.math`` with trust off."""
    html = body_of(paper)
    formulas = [unescape(m) for m in re.findall(FORMULA, html)]
    assert "$k$" in formulas
    assert any(re.fullmatch(r"\$\$\s*q_1 x.*\$\$", f, re.S) for f in formulas)
    assert "${\\cal F}$" in formulas and "${a \\choose b}$" in formulas
    assert "$$ a = b $$" in formulas
    tagged = next(f for f in formulas if "\\tag{1}" in f)
    assert "\\label" not in tagged and "x << y~~for~~all" in tagged
    aligned = next(f for f in formulas if "aligned" in f)
    assert aligned.startswith("$$\\begin{aligned}") and aligned.endswith("\\end{aligned}$$")
    outside = re.sub(r'<span class="math[^"]*"[^>]*>.*?</span>', "", html, flags=re.S)
    assert "$" not in outside and "\\" not in outside


def test_preamble_macros_are_expanded_in_formulas_and_in_words() -> None:
    pre = (
        "\\def\\half{{\\tfrac12}}\n\\newcommand\\opr[1]{\\operatorname{#1}}\n"
        "\\def\\Sym{\\opr{Sym}}\n\\renewcommand{\\subset}{\\subseteq}\n"
        "\\DeclareMathOperator{\\ch}{ch}\n\\newcommand{\\who}{T. \\emph{Esterson}}\n"
        "\\newcommand{\\pw}[2][2]{#2^{#1}}\n"
    )
    html = one(r"By \who: $\half \Sym A \subset \ch(G) \pw{x} \pw[3]{y}$.", pre)
    assert "By T. <em>Esterson</em>" in html
    assert (
        r"${\tfrac12} \operatorname{Sym} A \subseteq \operatorname{ch}(G) x^{2} y^{3}$"
        in unescape(html)
    )


def test_an_endless_macro_is_refused() -> None:
    with pytest.raises(tex.TexError, match=r"\\a"):
        one("$\\a$", "\\def\\a{\\b\\b}\n\\def\\b{\\a\\a}\n")


def test_dollars_inside_a_formula_s_words() -> None:
    html = unescape(one(r"$x = 1 \mbox{ if $y$ is odd}$ then"))
    assert r'<span class="math">$x = 1 \text{ if $y$ is odd}$</span>' in html


# --- refusals: by name, with the line, and never a dropped word -----------------------------------


@pytest.mark.parametrize(
    ("body", "construct"),
    [
        ("a\n\n\\begin{figure}x\\end{figure}", "\\begin{figure}"),
        ("a\n\n\\begin{itemize}\\item x\\end{itemize}", "\\begin{itemize}"),
        ("a\n\nb\\footnote{c}", "\\footnote"),
        ("a\n\n\\input{other}", "\\input"),
        ("a\n\n\\wibble{x}", "\\wibble"),
        ("a\n\n$\\wibble{x}$", "\\wibble"),
        ("a\n\n$\\href{https://example.org}{x}$", "\\href"),
        ("a\n\n\\setcounter{theo}{4}", "\\setcounter{theo}"),
        ("a\n\n\\bibliography{refs}", "\\bibliography"),
        ("a\n\n\\bf loud", "\\bf"),
        ("a\n\n{open", "{"),
        ("a\n\n$open", "$"),
        ("a\n\n\\begin{theo}x", "\\begin{theo}"),
    ],
)
def test_an_unknown_construct_is_refused_by_name(body: str, construct: str) -> None:
    with pytest.raises(tex.TexError) as e:
        one(body, "\\newtheorem{theo}{Theorem}\n")
    assert construct in e.value.construct
    assert e.value.line == 6  # documentclass, newtheorem, begin, a, blank, here


def test_a_source_that_is_no_document_is_refused() -> None:
    with pytest.raises(tex.TexError) as e:
        tex.convert("just words")
    assert "\\begin{document}" in e.value.construct


def test_markup_in_the_source_is_text() -> None:
    evil = '<script>alert(1)</script>" onmouseover="x'
    p = tex.convert(
        doc(
            f"\\title{{{evil}}}\n\\section{{{evil}}}\n{evil} $a<b{evil}$\n\n"
            f"\\begin{{thm}}[{evil}]\\label{{{'x<y'}}}{evil}\\end{{thm}}\n\\cite{{{'q<'}}}\n"
            f"\\begin{{thebibliography}}{{9}}\\bibitem{{q<}} {evil}\\end{{thebibliography}}",
            f"\\newtheorem{{thm}}{{{evil}}}\n",
        )
    )
    html = p.front + body_of(p)
    assert "<script" not in html and 'onmouseover="' not in html
    assert html.count("&lt;script&gt;") >= 6


# --- where a group's passage sits -----------------------------------------------------------------

LONG = (
    "The first sentence of this paragraph says one thing about the widgets of every graph here. "
    "Next the argument turns, and $f. X$ it goes on for long enough to stand alone on the page. "
    "Then H. Taylor remarks on a third thing that is also long enough to stand as its own piece."
)


def test_a_paragraph_breaks_at_the_sentence_where_a_step_starts() -> None:
    p = tex.convert(
        doc(LONG),
        places=[
            tex.Place("one", lines=(3, 3), quote="The first sentence"),
            tex.Place("two", lines=(3, 3), quote="it goes on for"),
            tex.Place("three", lines=(3, 3), quote="Taylor remarks"),
        ],
    )
    assert [b.marks for b in p.blocks] == [("one",), ("two",), ("three",)]
    assert [b.continues for b in p.blocks] == [False, True, True]
    assert words(p.blocks[1].html).startswith("Next the argument")
    assert words(p.blocks[2].html).startswith("Then H. Taylor")
    assert " ".join(words(b.html) for b in p.blocks) == words(one(LONG))


def test_a_break_never_strands_a_few_words_or_cuts_a_display_from_its_clause() -> None:
    text = (
        "Fix an $i$. The bound for this $i$ is then\n$$\na = b,\n$$\nwhere the last step uses "
        "nothing but arithmetic and the choice of the index made above. Done here."
    )
    p = tex.convert(
        doc(text),
        places=[
            tex.Place("a", quote="The bound for"),
            tex.Place("b", quote="where the last step"),
            tex.Place("c", quote="Done here"),
        ],
    )
    assert len(p.blocks) == 1 and p.blocks[0].marks == ("a", "b", "c")


def test_a_place_by_label_or_lines_alone_and_one_that_is_neither() -> None:
    n = SOURCE.split("\n").index("\\label{l1}") + 1
    p = tex.convert(
        SOURCE,
        places=[
            tex.Place("by-label", label="t11"),
            tex.Place("by-lines", lines=(n, n + 1)),
            tex.Place("split quote", label="t11", quote="For every $z \\geq 7$ $$ q_1"),
            tex.Place("nowhere"),
            tex.Place("gone", label="nolabel"),
        ],
    )
    theorem, lemma = find(p, "statement")
    assert set(theorem.marks) == {"by-label", "split quote"} and lemma.marks == ("by-lines",)
    assert set(p.unplaced) == {"nowhere", "gone"}


def test_every_word_of_the_source_is_on_the_page_in_order(paper: tex.Paper) -> None:
    """Complete means complete: each word of the body outside commands appears, in order."""
    said = words(body_of(paper))
    at = 0
    for w in ["widget", "number", "small", "Introduction", "fine", "always", "Still", "every",
              "The", "bound", "family", "members", "Proof", "have", "holds", "Part", "Esterson",
              "widgets", "Plain", "1902"]:  # fmt: skip
        at = said.index(w, at) + len(w)
