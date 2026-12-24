"""Azure cost-export signatures (detect-only)."""
from core.route.sniff import Signature

SIGNATURES = (
    Signature("azure", "cost_export", "csv", columns=frozenset({"subscription_id", "meter_category", "resource_group"})),
    Signature("azure", "cost_export", "csv", columns=frozenset({"subscription_id", "meter_category", "cost_in_billing_currency"})),
)
