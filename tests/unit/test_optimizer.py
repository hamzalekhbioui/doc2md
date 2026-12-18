from __future__ import annotations

import re
import time

import pytest
from hypothesis import given
from hypothesis import strategies as st

from doc2md import OptimizationIntegrityError, OptimizationRule, optimize
from doc2md.optimizer import optimize_pages
from doc2md.optimizer.blocks import Kind, parse, render
from doc2md.optimizer.edits import Edit
from doc2md.optimizer.verify import verify_content


def clean(text: str) -> str:
    return optimize(text).markdown


def paged(*pages: str) -> tuple[str, ...]:
    return optimize_pages(pages)[0]


# --- whitespace and layout -----------------------------------------------------------


def test_blank_lines_are_collapsed() -> None:
    assert clean("\n\na\n\n\n\nb\n\n\n") == "a\n\nb\n"


def test_trailing_whitespace_is_removed_but_line_breaks_survive() -> None:
    assert clean("one \ntwo   \nthree  \n\nfour") == "one\ntwo  \nthree\n\nfour\n"


def test_windows_line_endings() -> None:
    assert clean("a\r\n\r\n\r\nb\r\n") == "a\n\nb\n"


def test_empty_input() -> None:
    assert clean("") == ""
    assert clean(" \n\n ") == ""


def test_redundant_rules_are_dropped() -> None:
    assert clean("---\n\na\n\n---\n\n***\n\nb\n\n---") == "a\n\n---\n\nb\n"


def test_setext_heading_underline_is_not_a_rule() -> None:
    assert clean("Title\n---\n\n---\n\nbody") == "Title\n---\n\n---\n\nbody\n"


def test_stars_below_text_are_a_rule() -> None:
    assert clean("text\n***\n***\nmore") == "text\n***\nmore\n"


def test_only_standalone_empty_headings_are_removed() -> None:
    assert clean("##\n\ntext\n\n# Real") == "text\n\n# Real\n"


def test_typographic_bullets_become_list_items() -> None:
    assert clean("• one\n  ▪ two\n\uf0b7 three") == "- one\n  - two\n- three\n"


@pytest.mark.parametrize("text", ["+ added\n- removed", "* a\n* b", "○ maybe", "•no space"])
def test_meaningful_markers_are_left_alone(text: str) -> None:
    assert clean(text).strip() == text.strip()


# --- tables --------------------------------------------------------------------------


def test_empty_table_header_is_replaced_by_first_row() -> None:
    assert clean("|  |  |\n| --- | --- |\n| A | B |\n| 1 | 2 |") == (
        "| A | B |\n| --- | --- |\n| 1 | 2 |\n"
    )


def test_delimiter_row_is_never_promoted_to_header() -> None:
    table = "|  |  |\n| --- | --- |\n| --- | --- |\n| 1 | 2 |"
    assert clean(table) == "| | |\n| --- | --- |\n| --- | --- |\n| 1 | 2 |\n"


def test_table_padding_is_compacted_without_touching_cell_text() -> None:
    assert clean("| a    | b  c |\n| ---- | ---- |\n| x \\|  y |      |") == (
        "| a | b  c |\n| --- | --- |\n| x \\|  y | |\n"
    )


def test_one_empty_row_is_kept_as_separator() -> None:
    table = "| a |\n| --- |\n| |\n| 1 |\n| |\n| |\n| 2 |\n| |"
    assert clean(table) == "| a |\n| --- |\n| 1 |\n| |\n| 2 |\n"


# --- protected content ---------------------------------------------------------------


@pytest.mark.parametrize(
    "block",
    [
        "```python\nx = 1   \n\n\n\n• not a bullet\n#\n---\n\n---\n```",
        "~~~\n```\n\n\n\n~~~",
        "- item\n\n  ```\n  a\n\n\n  b\n  ```",
        "> ```\n> a   \n> ```",
        "    indented code   \n\n\n    more code",
        "$$\na   \n\n\nb\n$$",
        "<pre>\na   \n\n\nb\n</pre>",
        "<!-- note\n\n\nstill a note -->",
        "```\nnever closed\n\n\n\n| a   |",
    ],
)
def test_protected_blocks_are_untouched(block: str) -> None:
    assert clean(f"before\n\n{block}\n") == f"before\n\n{block}\n"


def test_front_matter_is_untouched() -> None:
    text = "---\ntitle: x   \n\n\ntags: [a]\n---\n\nbody\n"
    assert clean(text) == text


# --- embedded images -----------------------------------------------------------------


def test_base64_images_are_replaced_and_recorded() -> None:
    result = optimize(f"![logo](data:image/png;base64,{'iVBORw0KGgo' * 50})")
    assert result.markdown == "![logo](embedded-image-omitted)\n"
    assert result.report.changes[OptimizationRule.EMBEDDED_IMAGE] == 1
    assert len(result.report.removed[0].text) < 250


def test_base64_in_code_and_short_examples_are_kept() -> None:
    long = f"```\ndata:image/png;base64,{'A' * 500}\n```\n"
    assert clean(long) == long
    short = "Use `data:image/png;base64,AAAA` here.\n"
    assert clean(short) == short


# --- page furniture ------------------------------------------------------------------


def test_header_stays_once_and_page_numbers_go() -> None:
    pages = [f"ACME Corp\n\nText {w}\n\nPage {n} of 3" for n, w in enumerate("abc", 1)]
    optimized, report = optimize_pages(pages)
    assert optimized == ("ACME Corp\n\nText a", "Text b", "Text c")
    assert [(r.page, r.text) for r in report.removed] == [
        (1, "Page 1 of 3"),
        (2, "ACME Corp"),
        (2, "Page 2 of 3"),
        (3, "ACME Corp"),
        (3, "Page 3 of 3"),
    ]


@pytest.mark.parametrize(
    "footer",
    ["{n}", "- {n} -", "Page {n}", "{n} / 4", "Seite {n} von 4", "Página {n} de 4", "p. {n}"],
)
def test_page_number_styles(footer: str) -> None:
    pages = [f"Text {w}\n\n{footer.format(n=n)}" for n, w in enumerate("abcd", 1)]
    assert paged(*pages) == ("Text a", "Text b", "Text c", "Text d")


@pytest.mark.parametrize("footer", ["Annual report | {n}", "{n} | Annual report", "ACME  Page {n}"])
def test_footer_text_with_page_number_stays_once(footer: str) -> None:
    pages = [f"Text {w}\n\n{footer.format(n=n)}" for n, w in enumerate("abc", 1)]
    assert paged(*pages) == (f"Text a\n\n{footer.format(n=1)}", "Text b", "Text c")


def test_printed_numbers_that_differ_from_markers_stay_once() -> None:
    # "see page 12" in the text refers to printed numbers, so the mapping must survive.
    pages = [f"Text {w}\n\n{n + 10}" for n, w in enumerate("abc", 1)]
    assert paged(*pages) == ("Text a\n\n11", "Text b", "Text c")


@pytest.mark.parametrize(
    "line",
    ["# Section {n}", "Section {n}", "Invoice {n}", "Step {n} of the process", "Name:", "- item"],
)
def test_numbered_headings_and_labels_are_not_furniture(line: str) -> None:
    pages = tuple(f"{line.format(n=n)}\n\nText {w}" for n, w in enumerate("abcd", 1))
    assert paged(*pages) == pages


def test_numbers_that_do_not_count_with_the_pages_are_kept() -> None:
    pages = ("Total a\n\n250", "Total b\n\n17", "Total c\n\n99")
    assert paged(*pages) == pages


def test_two_pages_are_not_enough_evidence() -> None:
    assert paged("Same\n\na", "Same\n\nb") == ("Same\n\na", "Same\n\nb")


def test_header_missing_from_title_page_is_still_found() -> None:
    assert paged("Title", "Head\n\na", "Head\n\nb", "Head\n\nc") == (
        "Title",
        "Head\n\na",
        "b",
        "c",
    )


def test_repeated_line_in_the_middle_of_pages_is_kept() -> None:
    pages = tuple(f"Intro {w}\n\nImportant\n\nOutro {w}" for w in "abc")
    assert paged(*pages) == pages


def test_underline_goes_with_its_heading() -> None:
    assert paged("Head\n---\na", "Head\n---\nb", "Head\n---\nc") == ("Head\n---\na", "b", "c")


def test_forms_are_left_alone() -> None:
    form = "Request form\nDepartment\nApproved by\nSignature here\n\n"
    pages = tuple(f"{form}Value {w}" for w in "abc")
    assert paged(*pages) == pages


def test_tables_and_code_at_the_page_edge_are_kept() -> None:
    table = "| A | B |\n| --- | --- |\n| 1 | 2 |"
    pages = tuple(f"{table}\n\nText {w}\n\n```\nsame\n```" for w in "abc")
    assert paged(*pages) == pages


def test_clean_paged_file_reports_no_changes() -> None:
    text = "Intro\n\n<!-- page 1 -->\n\na\n\n<!-- page 2 -->\n\n<!-- page 3 -->\n\nb\n"
    result = optimize(text)
    assert result.markdown == text
    assert result.report.changes == {}


def test_page_markers_in_saved_files_are_understood() -> None:
    text = "\n\n".join(f"<!-- page {n} -->\n\nHead\n\nText {n}a" for n in (1, 2, 3))
    assert clean(text) == (
        "<!-- page 1 -->\n\nHead\n\nText 1a\n\n<!-- page 2 -->\n\nText 2a\n\n"
        "<!-- page 3 -->\n\nText 3a\n"
    )


# --- verifier ------------------------------------------------------------------------


@pytest.mark.parametrize("after", ["keep", "keep this word word", "keep this ward"])
def test_verifier_catches_unrecorded_changes(after: str) -> None:
    with pytest.raises(OptimizationIntegrityError, match="bug in doc2md"):
        verify_content("keep this word", after, [])


def test_verifier_accepts_recorded_removal() -> None:
    verify_content("keep this", "keep", [Edit(OptimizationRule.PAGE_FURNITURE, 1, "this")])


# --- hostile input -------------------------------------------------------------------


@pytest.mark.parametrize("start", ["|", "#", "x", "| - |\n| -", "a|b\n|", "a|b\n-|-\n|", "`", "-"])
@pytest.mark.parametrize("filler", [" ", "\t", "- ", "| ", "\\|", "$", "<!--", "1"])
def test_very_long_lines_take_linear_time(start: str, filler: str) -> None:
    # Regex backtracking would need minutes for this; linear code needs milliseconds.
    began = time.perf_counter()
    optimize_pages([start + filler * 100_000 + "x"] * 3)
    assert time.perf_counter() - began < 10


# --- properties ----------------------------------------------------------------------

LINES = st.sampled_from(
    [
        "", "", " ", "text", "more text  ", "Head", "Foot", "# T", "#", "---", "***", "===",
        "```", "````", "~~~", "    code  ", "\tcode", "• item", "- item", "  ▪ sub", "> quote",
        "| a   | b |", "|  |  |", "| --- | ---- |", "--- | ---", "| |", "a | b", "$$", "x $$ y",
        "<!-- c -->", "<!-- open", "-->", "<pre>", "</pre>", "key: v", "Name:", "\\| x",
        "Page 1", "Page 2", "Page 3 of 9", "1", "2", "3", "4", "ACME | 2", "3 | ACME",
    ]
)  # fmt: skip
TEXT = st.lists(LINES, max_size=25).map("\n".join)
PAGES = st.lists(st.lists(LINES, max_size=8).map("\n".join), max_size=7)
ANY_TEXT = st.one_of(TEXT, st.text(max_size=200))


@given(ANY_TEXT)
def test_parsing_is_lossless(text: str) -> None:
    assert render(parse(text)) == text


@given(ANY_TEXT)
def test_optimizing_twice_changes_nothing(text: str) -> None:
    once = clean(text)
    again = optimize(once)
    assert again.markdown == once
    assert again.report.changes == {}


@given(PAGES)
def test_optimizing_pages_twice_changes_nothing(pages: list[str]) -> None:
    once = paged(*pages)
    assert len(once) == len(pages)
    assert paged(*once) == once


@given(ANY_TEXT)
def test_no_word_is_lost_without_pages(text: str) -> None:
    def words(value: str) -> list[str]:
        return sorted(re.findall(r"\w+", value))

    assert words(clean(text)) == words(text)


@given(ANY_TEXT)
def test_protected_blocks_survive_unchanged(text: str) -> None:
    # Compared by line: neighbouring blocks may merge when a heading between them goes.
    def protected(value: str) -> list[str]:
        return [
            x for block in parse(value) if block.kind is Kind.PROTECTED for x in block.lines if x
        ]

    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    assert protected(clean(text)) == protected(normalized)
