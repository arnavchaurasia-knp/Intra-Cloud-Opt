"""Supported routes for this engine (D-AGNOSTIC: the table lives in the adapter, not in core).

Same-cloud on AWS is the only route in v1. AWS -> GCP stays in the sibling engine (cur-web) until the later
refactor, so the gate reports it as unsupported here.
"""
from core.schema.route_record import SupportedRoutes

SOURCE_ID = "aws"

SUPPORTED_ROUTES: SupportedRoutes = {
    (SOURCE_ID, SOURCE_ID): "aws_same_cloud",
}
