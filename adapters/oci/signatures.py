"""OCI cost-report signatures (detect-only)."""
from core.route.sniff import Signature

SIGNATURES = (
    Signature("oci", "cost_report", "csv", columns=frozenset({"line_item_tenant_id", "product_service", "cost_my_cost"})),
)
