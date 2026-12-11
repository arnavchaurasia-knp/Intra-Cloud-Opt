"""GCP billing-export signatures (detect-only: routed to an unsupported-route stop)."""
from core.route.sniff import Signature

SIGNATURES = (
    Signature("gcp", "billing_export", "csv", columns=frozenset({"billing_account_id", "sku_description", "project_id"})),
    Signature("gcp", "billing_export", "csv", columns=frozenset({"billing_account_id", "service_description", "sku_description"})),
)
