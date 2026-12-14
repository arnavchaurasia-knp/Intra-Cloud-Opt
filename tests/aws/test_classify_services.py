"""Service normalisation and classification of network lines."""
from adapters.aws.normalizer import canonical_service


def test_rds_engine_named_product_is_rds():
    # the twin path and the levers test for "rds"; the alias table's finer key used to fall outside both
    assert canonical_service("Amazon Relational Database Service for MySQL Community Edition") == "rds"
    assert canonical_service("Amazon Relational Database Service for MySQL Community Edition Reserved Instances") == "rds"
    assert canonical_service("Amazon Relational Database Service for PostgreSQL") == "rds"
