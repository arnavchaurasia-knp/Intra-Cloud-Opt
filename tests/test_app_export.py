"""Downloads and confirmations served by the web app, on a hand-built Report (offline, no snapshot needed)."""
import io
from decimal import Decimal as D

from openpyxl import load_workbook

from core.money import Money
from server import export
from core.report import report as rpt
from core.coverage import Bucket
from server.app import EXPORTS, confirmations


def _m(x):
    return Money(D(x), "USD")


def _report():
    rows = [rpt.ReportRow("F01", "=HYPERLINK(1)", _m("100"), Bucket.TWINNABLE, "optimized", recommended="gp3",
                          saving_low=_m("20"), saving_high=_m("20"), potential_saving=_m("5"), confirm_key="isa_compatible",
                          confirm_scope=("region", "us-east-1")),
            rpt.ReportRow("F02", "<b>vm</b>", _m("50"), Bucket.TWINNABLE, "optimized", recommended="m7i",
                          saving_low=_m("10"), saving_high=_m("10"), potential_saving=_m("7"), confirm_key="isa_compatible",
                          confirm_scope=("region", "us-east-1"))]
    return rpt.build(rows, _m("150"), "snap", "2026-12-09")


def test_every_export_format_builds():
    rep = _report()
    for fmt, (_, _, make) in EXPORTS.items():
        assert make(rep, "Acme"), fmt


def test_workbook_keeps_bill_text_from_becoming_a_formula():
    wb = load_workbook(io.BytesIO(export.to_xlsx(_report())))
    cell = wb["Rows"]["B2"]
    assert cell.data_type == "s" and cell.value.startswith("'=")


def test_summary_escapes_text_and_states_the_headline():
    page = export.to_summary_html(_report(), "<Acme>")
    assert "&lt;Acme&gt;" in page and "<b>vm</b>" not in page and "30.00 USD" in page


def test_confirmations_group_by_key_and_scope():
    items = confirmations(_report())
    assert [(i["key"], i["scope_id"], i["saving"], i["rows"]) for i in items] == [("isa_compatible", "us-east-1", 12.0, 2)]


def test_totals_csv_keeps_each_level_of_proof_on_its_own_line():
    text = export.totals_csv(_report())
    assert "Headline saving (low),30.0" in text and "If you confirm (not in headline),12.0" in text


def test_region_choice_reaches_the_pipeline_only_when_made(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from server import app
    seen = []
    ok = SimpleNamespace(sniff=SimpleNamespace(source_cloud="x", shape="y", input_format=SimpleNamespace(value="csv"),
                                               confidence=SimpleNamespace(value="high"), cost_basis_hint=SimpleNamespace(value="od"),
                                               evidence=[]),
                         gate=SimpleNamespace(outcome=app.GateOutcome.PROCEED, reason=""))

    def fake_run(*a, **k):
        seen.append(k["region_hint"])
        raise app.pipeline.InputError("stop here")

    monkeypatch.setattr(app, "route", lambda *a: ok)
    monkeypatch.setattr(app.pipeline, "run", fake_run)
    state = app.State(SimpleNamespace(offers=()), None)
    for region in ("ap-south-1", ""):
        state.run_job(app.Job("j", "p", "f", tmp_path / "f", region))
    assert seen == ["ap-south-1", None]


def test_regions_come_from_the_loaded_offers():
    from server import app
    from core.schema.offer import Catalog, Offer
    cat = Catalog("s", "2026-12-09", "USD", tuple(Offer("a", "compute.vm", r, {}, {}, ()) for r in ("b-2", "a-1", "b-2")))
    assert app.State(cat, None).regions() == ["a-1", "b-2"]
