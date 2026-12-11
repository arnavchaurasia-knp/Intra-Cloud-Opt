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
    Signature("aws", "usage_type_export", "csv", columns=frozenset({"usage_type", "unit", "total"}),
              row_regex=(_AWS_USAGE_TOKENS,), ingestible=False,
              note="usage-type export: no service, region or resource columns; cost and quantity are separate files"),
    Signature("aws", "service_totals", "csv", columns=frozenset({"service"}),
              header_regex=(r"EC2-Instances\(\$\)|Relational Database Service\(\$\)|CloudWatch\(\$\)",), ingestible=False,
              note="per-service totals only (no usage lines): no per-resource recommendations are possible"),
    Signature("aws", "console_pdf", "pdf", text_regex=(r"AWS bill summary", r"Billing period", r"Total in USD")),
    Signature("aws", "gst_invoice", "pdf", text_regex=(r"GST Invoice", r"Amazon Web Services"), ingestible=False,
              note="GST tax invoice: INR, per-service totals only, no usage lines"),
)
