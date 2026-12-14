"""RDS instance-hour decoding when the line text omits the engine."""
from adapters.aws import managed


def test_engine_comes_from_product_name_when_line_text_is_cut_off():
    d = managed.decode("rds", "", "$ 0.904 per RDS db.m6g.2xlarge Single-AZ instance hour (or partial hour) running",
                       "Amazon Relational Database Service for PostgreSQL")
    assert isinstance(d, managed.Decoded) and d.offer_ref == "db.m6g.2xlarge/postgresql/none/single_az/none"


def test_label_export_with_the_engine_in_the_text_decodes():
    d = managed.decode("rds", "", "MySQL - db.m5.xlarge Multi-AZ", "RDS")
    assert isinstance(d, managed.Decoded) and d.offer_ref == "db.m5.xlarge/mysql/none/multi_az/none"


def test_unknown_engine_stays_unknown_and_is_named_correctly():
    # an instance hour with the engine stated nowhere: no twin, and the reason says so
    assert managed.decode("rds", "", "db.m5.xlarge Multi-AZ", "RDS") == "aws:managed_engine_unknown"
    assert managed.decode("rds", "db.m5.xlarge", "", "Amazon RDS") == "aws:managed_engine_unknown"


def test_licensed_engine_in_the_product_name_is_not_guessed():
    r = managed.decode("rds", "", "$1 per RDS db.m5.xlarge Multi-AZ instance hour (or partial hour) running", "Amazon RDS for SQL Server")
    assert isinstance(r, str) and r.startswith("aws:managed_engine_or_licence_not_modelled")


def test_storage_and_backup_lines_are_not_instance_hours():
    assert managed.decode("rds", "", "$0.1 per GB-month of provisioned storage db.m5.xlarge Multi-AZ", "RDS") == "aws:managed_not_an_instance_hour"
