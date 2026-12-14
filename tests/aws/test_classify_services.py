"""Service normalisation and classification of network lines."""
from decimal import Decimal

from adapters.aws.bill import BillLine, Shape
from adapters.aws.classify import classify
from adapters.aws.normalizer import canonical_service
from core.coverage import Bucket


def _line(service, usage_type="", description="", shape=Shape.CONSOLE_PDF):
    return BillLine(row_id="P1", shape=shape, service=service, product_code=None, usage_type=usage_type, line_type="Usage",
                    region_raw="", resource_id="", quantity=Decimal(1), unit="", cost=Decimal(10), public_od=None,
                    description=description)


def test_rds_engine_named_product_is_rds():
    # the twin path and the levers test for "rds"; the alias table's finer key used to fall outside both
    assert canonical_service("Amazon Relational Database Service for MySQL Community Edition") == "rds"
    assert canonical_service("Amazon Relational Database Service for MySQL Community Edition Reserved Instances") == "rds"
    assert canonical_service("Amazon Relational Database Service for PostgreSQL") == "rds"


def test_network_lines_do_not_claim_an_architecture_reason():
    for usage in ("APS3-DataTransfer-Out-Bytes", "APS3-NatGateway-Hours", "APS3-PublicIPv4:InUseAddress"):
        bucket, reason = classify(_line("Amazon Elastic Compute Cloud", usage, shape=Shape.CUR))
        assert bucket is Bucket.NETWORK_TRANSFER
        assert reason == "no_like_for_like_twin"
