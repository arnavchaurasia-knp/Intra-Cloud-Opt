"""Bill line -> coverage bucket (D-COVERAGE), shared by every input shape.

Decision order: the CUR line-item type first (it states what the line IS), then the usage type for the few charges
that cut across services (network, snapshots, volumes), then the canonical service. Anything not recognised is
UNCLASSIFIED and reported loudly, never guessed. Reasons are structured values, never read back from free text.
"""
from __future__ import annotations

import re

from adapters.aws.bill import BillLine
from adapters.aws.normalizer import canonical_service
from adapters.aws.region import strip_region_prefix
from core.coverage import Bucket

_LEDGER = {"SavingsPlanNegation", "SavingsPlanRecurringFee", "SavingsPlanUpfrontFee", "SavingsPlanAmortizedUpfrontFee",
           "SavingsPlanCoveredUsage_fee", "RIFee", "Fee_commitment"}
_ADJUST = {"Credit", "Refund", "Discount", "EdpDiscount", "PrivateRateDiscount", "BundledDiscount",
           "SppDiscount", "DistributorDiscount"}
_NOT_RESOURCE = {"Tax", "Fee"}
_NETWORK_PREFIX = ("DataTransfer", "NatGateway", "PublicIPv4", "LoadBalancerUsage", "VpcEndpoint", "AWS-Out", "AWS-In",
                   "CloudFront-Out", "Regional-Bytes")
_USAGE_PRICED = {"s3", "cloudwatch", "lambda", "sqs", "sns", "kms", "route53", "ses", "secretsmanager", "states",
                 "events", "xray", "cloudtrail", "config", "apigateway", "athena", "glue", "cloudfront", "waf"}
_NOT_RESOURCE_SERVICES = {"support", "supportbusiness", "tax", "marketplace", "edp", "discounts", "refund"}
# Loader-grouped service labels ("AWS Developer/Management Services (misc)") carry no product; these usage types name it.
_USAGE_TYPE_HINTS = (("Build-Min", "codebuild"), ("actionExecutionMinute", "codepipeline"), ("OnDemand-StreamHour", "kinesis"))
_NETWORK_RE = re.compile(r"(DataTransfer-|-AWS-(In|Out)-Bytes$|^AWS-(In|Out)-Bytes$)")
_COMPUTE_PREFIX = ("BoxUsage", "SpotUsage", "HeavyUsage", "CPUCredits", "DedicatedUsage", "Unused")


def classify(line: BillLine) -> tuple[Bucket, str]:
    lt, ut = line.line_type, strip_region_prefix(line.usage_type)
    if lt in _LEDGER or ut.startswith("ComputeSP") or "SavingsPlanNegation" in line.description:
        return Bucket.COMMITMENT_LEDGER, "commitment_ledger"
    if lt in _ADJUST:
        return Bucket.ADJUSTMENTS, "adjustment"
    if lt == "Tax" or (not lt and not ut and "tax" in line.description.lower()):
        return Bucket.NOT_A_RESOURCE, "tax"
    if lt == "Fee" or line.billing_entity.lower() == "aws marketplace" or ut.startswith(("SoftwareUsage", "Dollar")):
        return Bucket.NOT_A_RESOURCE, "marketplace" if "marketplace" in line.billing_entity.lower() or \
            ut.startswith("SoftwareUsage") else "not_a_resource"
    if not ut:
        return (Bucket.ADJUSTMENTS, "adjustment") if line.cost < 0 else (Bucket.UNCLASSIFIED, "unrecognized_usage_type")
    svc = canonical_service(line.service, line.product_code)
    if svc is None:
        svc = next((v for k, v in _USAGE_TYPE_HINTS if k in ut), None)
        if svc is not None:
            return Bucket.USAGE_PRICED, "usage_priced"
    if svc in _NOT_RESOURCE_SERVICES:
        return Bucket.NOT_A_RESOURCE, "not_a_resource"
    if ut.startswith(_NETWORK_PREFIX) or _NETWORK_RE.search(ut) or svc in ("datatransfer", "vpc", "elb", "directconnect", "transitgateway", "vpn"):
        return Bucket.NETWORK_TRANSFER, "architecture_dependent"
    if svc in ("ec2", "ebs"):
        if "EBS:VolumeUsage" in ut or "EBS:VolumeP-" in ut:
            return Bucket.TWINNABLE, ""
        if "EBS:Snapshot" in ut:
            return Bucket.NO_TWIN_YET, "no_rule_yet"
        if ut.startswith(_COMPUTE_PREFIX):
            return Bucket.NO_TWIN_YET, "aws:compute_facts_not_mapped_yet"
        return Bucket.UNCLASSIFIED, "unrecognized_usage_type"
    if svc in _USAGE_PRICED:
        return Bucket.USAGE_PRICED, "usage_priced"
    if svc is not None:
        return Bucket.NO_TWIN_YET, "no_rule_yet"
    return Bucket.UNCLASSIFIED, "unrecognized_product"
