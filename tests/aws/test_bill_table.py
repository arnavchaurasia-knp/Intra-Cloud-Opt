"""Description / quantity / amount tables (adapters/aws/bill_table.py): rewrite limits, region rules, routing."""
from decimal import Decimal

import pytest

from adapters.aws import bill_table
from adapters.registry import ROUTES, SIGNATURES
from core.route.gate import route
from core.schema.route_record import GateOutcome


def _w(tmp_path, text):
    p = tmp_path / "bill"                       # no extension: the router never uses one
    p.write_text(text)
    return p


REGIONLESS = ("Service,Description,Quantity,Unit,Cost (USD)\n"
        "Elastic Compute Cloud,Linux/UNIX - m5.large,2537.317,Hrs,256.27\n"
        "Elastic Compute Cloud,Spot - m5.large (Zone #53),79.742,Hrs,3.09\n"
        "Elastic Compute Cloud,EBS - gp2 Storage,593,GB-Mo,67.6\n"
        "RDS,Provisioned Storage - gp2 Multi-AZ,342,GB-Mo,89.6\n"
        "S3,Storage (N. Virginia),1.381,GB-Mo,0.03\n")


def test_routes_to_the_table_reader(tmp_path):
    rec = route(_w(tmp_path, REGIONLESS), SIGNATURES, ROUTES)
    assert rec.gate.outcome is GateOutcome.PROCEED and rec.sniff.shape == "labelled_lines"


def test_rewrites_only_the_unambiguous_lines_and_keeps_amounts(tmp_path):
    lines = bill_table.parse(_w(tmp_path, REGIONLESS), "ap-south-1")
    d = [l.description for l in lines]
    assert d[0].startswith("On Demand Linux m5.large Instance Hour")
    assert d[1] == "Spot - m5.large (Zone #53)"                     # spot is never turned into On-Demand
    assert "(gp2) provisioned storage" in d[2]
    assert d[3] == "Provisioned Storage - gp2 Multi-AZ"             # a database volume is not an EBS volume
    assert [l.cost for l in lines] == [Decimal(x) for x in ("256.27", "3.09", "67.6", "89.6", "0.03")]


def test_a_region_on_another_line_is_never_borrowed(tmp_path):
    lines = bill_table.parse(_w(tmp_path, REGIONLESS))                    # no hint; one line mentions N. Virginia only in its own text
    assert [l.region_raw for l in lines[:4]] == ["", "", "", ""]


def test_hint_fills_only_region_less_lines_and_is_noted(tmp_path):
    lines, notes = bill_table.parse_with_notes(_w(tmp_path, REGIONLESS), "ap-south-1")
    assert lines[0].region_raw == "ap-south-1" and any("operator-supplied" in n for n in notes)


def test_summary_rows_are_dropped(tmp_path):
    p = _w(tmp_path, "Category,Service,Sub Service / Instance,Region,Usage,Rate USD,Amount USD\n"
                     "Summary,AWS Total,,ap-south-1,,,100\n"
                     "EC2,On Demand Linux,t3a.small,ap-south-1,10 hrs,0.0123,0.12\n")
    lines, notes = bill_table.parse_with_notes(p)
    assert len(lines) == 1 and lines[0].region_raw == "ap-south-1" and any("dropped" in n for n in notes)


SECTIONED = ("=== BILLING SUMMARY ===,,,,\nBilling Period,Dec 2025,,,\nTotal Amount (USD),110,,,\n,,,,\n"
             "=== SERVICE SUMMARY ===,,,,\nService Name,Pre-tax (USD),Tax (USD),Post-tax (USD),\nElastic Compute Cloud,100,10,110,\nTOTAL,100,10,110,\n,,,,\n"
             "=== DETAILED CHARGES ===,,,,\nService,Description,Quantity,Unit,Cost (USD)\n"
             "Elastic Compute Cloud,Linux/UNIX - m5.large,10,Hrs,60\nElastic Compute Cloud,EBS - gp2 Storage,100,GB-Mo,40\n,,,,\n"
             "=== ACCOUNT BREAKDOWN ===,,,,\nAccount,Name,Cost,,\n111,Prod,100,,\n")


def test_sectioned_csv_reads_only_the_detailed_charges(tmp_path):
    p = _w(tmp_path, SECTIONED)
    assert route(p, SIGNATURES, ROUTES).sniff.shape == "labelled_lines"
    lines, notes = bill_table.parse_with_notes(p, "ap-south-1")
    assert [l.cost for l in lines] == [Decimal("60"), Decimal("40")] and any("DETAILED CHARGES" in n for n in notes)


def test_workbook_of_itemised_sheets(tmp_path):
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active.title = "Billing Summary"
    wb.active.append(["Billing Period", "Account ID", "Service Provider", "Total INR", "Total USD"]); wb.active.append(["Dec", "1", "AWS", 1, 150])
    ws = wb.create_sheet("Spend by Service"); ws.append(["Service", "Region", "Amount USD"]); ws.append(["EC2", "ap-south-1", 150])
    ws = wb.create_sheet("EC2 On Demand"); ws.append(["Instance Type", "Hours", "Rate USD", "Amount USD"]); ws.append(["m5.large", 100, 0.1, 10])
    ws = wb.create_sheet("EC2 Spot"); ws.append(["Instance Type", "Hours", "Amount USD"]); ws.append(["m5.large", 50, 5]); ws.append(["Other Spot Instances", None, 7])
    ws = wb.create_sheet("EBS"); ws.append(["Storage Type", "Usage", "Rate USD", "Amount USD"]); ws.append(["gp2", "593 GB-month", 0.114, 67.6])
    p = tmp_path / "wb"
    wb.save(p)
    assert route(p, SIGNATURES, ROUTES).sniff.shape == "labelled_lines"
    lines, notes = bill_table.parse_with_notes(p)
    assert [l.cost for l in lines] == [Decimal(x) for x in ("10", "5", "7", "67.6")]
    assert lines[0].description.startswith("On Demand Linux m5.large Instance Hour")
    assert lines[1].description == "Spot - m5.large" and "(gp2) provisioned storage" in lines[3].description
    assert {l.region_raw for l in lines} == {"ap-south-1"}                       # named by the file itself, no hint
    assert any("not itemised" in n for n in notes)


def test_managed_services_are_not_filed_under_ec2():
    assert bill_table._infer_service("$ 0.904 per RDS db.m6g.xlarge Multi-AZ instance hour running PostgreSQL") == "Amazon Relational Database Service"
    assert bill_table._infer_service("On Demand DMS r6i.large Instance Hour") == "AWS Database Migration Service"
    assert bill_table._infer_service("$0.34 per On Demand Linux c5.2xlarge Instance Hour") == "Amazon Elastic Compute Cloud"
