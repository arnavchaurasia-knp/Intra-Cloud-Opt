"""Aligned-export usage-type spellings: OnDemand:<type>, <volume>-storage and a bare db.<class>."""
from decimal import Decimal

from adapters.aws import compute, ebs, managed
from adapters.aws.bill import BillLine, Shape
from adapters.aws.classify import classify
from core.coverage import Bucket


def _line(service, usage_type, shape=Shape.CUR):
    return BillLine(row_id="C1", shape=shape, service=service, product_code=None, usage_type=usage_type, line_type="Usage",
                    region_raw="ap-south-1", resource_id="", quantity=Decimal(1), unit="", cost=Decimal(10), public_od=None, description="")


def test_ondemand_usage_type_is_an_instance_hour():
    assert compute.line_kind("OnDemand:m5.large") == "box"
    assert compute.decode_instance("OnDemand:m5.large", "")[0] == "m5.large"
    assert compute.decode_instance("APS3-BoxUsage:m5.xlarge", "")[0] == "m5.xlarge"


def test_short_volume_usage_type():
    assert ebs.decode_volume_usage("gp3-storage") == ("gp3", "")
    assert ebs.decode_volume_usage("gp2-storage")[0] == "gp2"
    assert ebs.decode_volume_usage("EBS:VolumeUsage.gp3")[0] == "gp3"
    bucket, _ = classify(_line("Amazon EBS", "gp3-storage"))
    assert bucket is Bucket.TWINNABLE


def test_ondemand_instance_line_is_twinnable():
    bucket, _ = classify(_line("Amazon EC2", "OnDemand:m5.large"))
    assert bucket is Bucket.TWINNABLE


def test_bare_database_class_names_the_missing_engine():
    assert managed.decode("rds", "db.m5.xlarge", "", "Amazon RDS") == "aws:managed_engine_unknown"
