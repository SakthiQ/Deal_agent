"""A1 Ingestion: cleaning, chunk IDs, coverage, fail-fast, and the gold labels point at real chunks."""

import json
import re
from pathlib import Path

import pymupdf
import pytest

from deal_review.agents.ingestion import IngestionError, ingest
from deal_review.domain.models import GoldCase
from deal_review.infrastructure.clause_splitter import split
from deal_review.infrastructure.parsers import detect_type, parse_document
from deal_review.infrastructure.text_cleaning import Para, normalize_line

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
CASES = ["normal_northwind", "edge_harborpoint"]
CHUNK_ID = re.compile(
    r"^p\d{2}-(s\d+(\.\d+)*|art\d+|sch\d+)-(c\([a-z]\)|p\d{2})(\.\d+)?(~\d+)?$|^p\d{2}-para\d{2}$"
)


@pytest.fixture(scope="module", params=CASES)
def case(request: pytest.FixtureRequest):
    return request.param, ingest(SAMPLES / request.param / "deal.pdf")


def test_ids_are_unique_and_well_formed(case) -> None:
    _, doc = case
    ids = [c.chunk_id for c in doc.chunks]
    assert len(ids) == len(set(ids))
    assert all(CHUNK_ID.match(i) for i in ids), [i for i in ids if not CHUNK_ID.match(i)]


def test_ingestion_is_deterministic() -> None:
    path = SAMPLES / "edge_harborpoint" / "deal.pdf"
    a, b = ingest(path), ingest(path)
    assert [c.chunk_id for c in a.chunks] == [c.chunk_id for c in b.chunks]
    assert a.sha256 == b.sha256


def test_splitter_coverage_is_high(case) -> None:
    _, doc = case
    assert doc.coverage > 0.95


def test_cleaning_removes_headers_footers_ligatures_and_broken_words(case) -> None:
    _, doc = case
    text = doc.full_text
    assert "CONFIDENTIAL" not in text
    assert not re.search(r"^Page \d+$", text, re.M)
    assert not any(ch in text for ch in "\ufb01\ufb02\ufb00\ufb03\u00ad\u200b")
    assert not re.search(r"\w- \w", text)  # "indem- nification" must have been rejoined
    assert "Indebtedness" in text and "out-of-pocket" in text  # real compounds keep their hyphen


def test_clause_ids_follow_the_structure() -> None:
    doc = ingest(SAMPLES / "normal_northwind" / "deal.pdf")
    by_id = {c.chunk_id: c for c in doc.chunks}
    c = by_id["p11-s7.1-c(a)"]
    assert c.section == "7.1" and c.clause == "a" and c.page == 11
    assert "3.50:1.00" in c.text
    assert by_id["p19-sch1-p03"].text.startswith("Applicable Margin")


def test_clause_that_runs_onto_the_next_page_gets_a_new_chunk_on_that_page() -> None:
    doc = ingest(SAMPLES / "normal_northwind" / "deal.pdf")
    ids = [c.chunk_id for c in doc.chunks]
    assert "p11-s7.3-c(b)" in ids and "p12-s7.3-c(b)" in ids


def test_planted_text_is_where_the_labels_say() -> None:
    nw = {c.chunk_id: c.text for c in ingest(SAMPLES / "normal_northwind" / "deal.pdf").chunks}
    hp = {c.chunk_id: c.text for c in ingest(SAMPLES / "edge_harborpoint" / "deal.pdf").chunks}
    assert "sixty (60) days" in nw["p11-s7.2-c(a)"]
    assert "3.25%" in hp["p06-s3.1-c(a)"] and "3.75%" in hp["p18-sch1-p03"]
    assert "nine (9) years" in hp["p07-s4.1-p01"]


def test_planted_absences_hold_in_the_harbor_point_text() -> None:
    text = ingest(SAMPLES / "edge_harborpoint" / "deal.pdf").full_text.lower()
    for word in (
        "guarant",
        "cross-default",
        "cross default",
        "other indebtedness",
        "material indebtedness",
        "governing law",
        "governed by",
        "laws of the state",
        "construed in accordance",
    ):
        assert word not in text, word
    assert "governing documents" in text  # the decoy


@pytest.mark.parametrize("name", CASES)
def test_gold_labels_validate_and_point_at_real_chunks(name: str) -> None:
    gold = GoldCase.model_validate(json.loads((SAMPLES / name / "expected.json").read_text("utf-8")))
    ids = {c.chunk_id for c in ingest(SAMPLES / name / "deal.pdf").chunks}
    for key, term in gold.terms.items():
        for chunk in term.chunks:
            assert chunk in ids, f"{name}: {key} cites {chunk}, which does not exist"
    assert set(gold.rules) == {f"CR-{i:02d}" for i in range(1, 13)}


def test_gold_expectations_match_the_policy_numbers() -> None:
    hp = json.loads((SAMPLES / "edge_harborpoint" / "expected.json").read_text("utf-8"))
    verdicts = {k: v["verdict"] for k, v in hp["rules"].items()}
    assert [k for k, v in verdicts.items() if v == "fail"] == ["CR-04", "CR-07", "CR-09", "CR-11"]
    assert [k for k, v in verdicts.items() if v == "needs_human_review"] == ["CR-01", "CR-05"]


def test_normalize_line() -> None:
    assert normalize_line("\ufb01rst\u200bly\xa0 done") == "firstly done"


def test_fallback_ids_when_no_section_is_found() -> None:
    paras = [Para(1, "Just a loose paragraph."), Para(1, "And another one."), Para(2, "Third.")]
    ids = [c.chunk_id for c in split(paras).chunks]
    assert ids == ["p01-para01", "p01-para02", "p02-para01"]
    assert split(paras).coverage == 0.0


def test_long_chunks_are_cut_at_sentence_boundaries() -> None:
    long = "Section 1.1 Big. " + " ".join(f"This is sentence number {i}." for i in range(120))
    chunks = split([Para(1, long)]).chunks
    assert len(chunks) > 1
    assert all(len(c.text) <= 1500 for c in chunks)
    assert chunks[0].chunk_id == "p01-s1.1-p01" and chunks[1].chunk_id == "p01-s1.1-p01.2"


def test_sub_items_stay_with_their_parent_clause() -> None:
    paras = [
        Para(1, "Section 7.3 Negative Covenants. The Borrower shall not:"),
        Para(1, "(a) Indebtedness. Incur debt other than"),
        Para(1, "(i) trade payables, and"),
        Para(1, "(ii) the Loan."),
        Para(1, "(b) Liens. Create any Lien."),
    ]
    chunks = split(paras).chunks
    assert [c.chunk_id for c in chunks] == ["p01-s7.3-p01", "p01-s7.3-c(a)", "p01-s7.3-c(b)"]
    assert "(ii) the Loan." in chunks[1].text


def test_fails_fast_on_a_scanned_document(tmp_path: Path) -> None:
    pdf = tmp_path / "scan.pdf"
    doc = pymupdf.open()
    doc.new_page()  # a page with no text layer
    doc.save(pdf)
    with pytest.raises(IngestionError, match="scanned"):
        ingest(pdf)


def test_document_type_is_detected_by_content_then_extension(tmp_path: Path) -> None:
    assert detect_type(SAMPLES / "normal_northwind" / "deal.pdf") == "pdf"
    assert detect_type(SAMPLES / "normal_northwind" / "deal.md") == "md"
    odd = tmp_path / "noext"
    odd.write_bytes(b"%PDF-1.7 rest")
    assert detect_type(odd) == "pdf"


def test_markdown_and_pdf_give_the_same_clause_structure() -> None:
    md = ingest(SAMPLES / "normal_northwind" / "deal.md")
    sections = {(c.section, c.clause) for c in md.chunks if c.section}
    assert ("7.1", "a") in sections and ("9.1", "f") in sections
    pages = parse_document(SAMPLES / "normal_northwind" / "deal.md")
    assert len(pages) == 12  # one page per explicit page break
