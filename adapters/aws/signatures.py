"""AWS bill signatures for the router (content only). One per document shape; ingestible shapes feed the pipeline."""
from __future__ import annotations

from core.route.sniff import Signature
from core.schema.route_record import CostBasisHint as B

_AWS_USAGE_TOKENS = (r"(BoxUsage|EBS:|VolumeUsage|DataTransfer|Requests-Tier|TimedStorage|NatGateway|InstanceUsage|"
                     r"Lambda-GB|HeavyUsage|NodeUsage|CW:|Aurora:)")

SIGNATURES = (
    Signature("aws", "cur", "csv", columns=frozenset({"line_item_usage_type", "line_item_unblended_cost", "line_item_product_code"}),
              cost_basis=B.UNBLENDED),
    Signature("aws", "flat_6col", "csv", columns=frozenset({"service", "region", "custom_usage_type", "usage_quantity", "cost"})),
    Signature("aws", "flat_6col", "xlsx", columns=frozenset({"service", "region", "custom_usage_type", "usage_quantity", "cost"})),
    # CUR 2.0 / legacy CUR saved as a spreadsheet, and the cut-down CUR a person re-typed (product name instead of product code)
    Signature("aws", "cur", "xlsx", columns=frozenset({"line_item_usage_type", "line_item_unblended_cost", "line_item_product_code"}),
              cost_basis=B.UNBLENDED),
    Signature("aws", "cur", "xlsx", columns=frozenset({"line_item_usage_type", "line_item_unblended_cost", "product_product_name"}),
              cost_basis=B.UNBLENDED),
    # description / quantity / amount tables (adapters/aws/bill_table.py layouts A-E)
    *(Signature("aws", "labelled_lines", f, columns=frozenset(cols))
      for f in ("csv", "xlsx") for cols in (
          {"description", "usage_quantity", "amount_in_usd"},
          {"description", "usage", "quantity", "amount_in_usd"},
          {"service", "description", "quantity", "unit", "cost_usd"},
          {"line_item_line_item_description", "unblended_cost", "usage"},
          {"category", "service", "sub_service_instance", "region", "usage", "amount_usd"})),
    # a sectioned csv ("=== BILLING SUMMARY ===" ... "=== DETAILED CHARGES ===") and a workbook of itemised sheets (bill_table.py)
    Signature("aws", "labelled_lines", "csv", header_regex=(r"=== BILLING SUMMARY ===",)),
    Signature("aws", "labelled_lines", "xlsx", columns=frozenset({"billing_period", "account_id", "service_provider", "total_inr", "total_usd"})),
    Signature("aws", "service_totals", "csv", columns=frozenset({"month", "service", "usage_with_units", "cost_usd"}), ingestible=False,
              note="monthly per-service totals with mixed units in one cell: no per-resource recommendations are possible"),
    Signature("aws", "usage_type_export", "csv", columns=frozenset({"usage_type", "unit", "total"}),
              row_regex=(_AWS_USAGE_TOKENS,), ingestible=False,
              note="usage-type export: no service, region or resource columns; cost and quantity are separate files"),
    Signature("aws", "service_totals", "csv", columns=frozenset({"service"}),
              header_regex=(r"EC2-Instances\(\$\)|Relational Database Service\(\$\)|CloudWatch\(\$\)",), ingestible=False,
              note="per-service totals only (no usage lines): no per-resource recommendations are possible"),
    Signature("aws", "console_pdf", "pdf", text_regex=(r"AWS (estimated )?bill summary", r"Billing period", r"Total in USD")),
    Signature("aws", "gst_invoice", "pdf", text_regex=(r"GST Invoice", r"Amazon Web Services"), ingestible=False,
              note="GST tax invoice: INR, per-service totals only, no usage lines"),
)
