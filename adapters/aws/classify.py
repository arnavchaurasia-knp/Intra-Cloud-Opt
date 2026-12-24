"""Bill line -> coverage bucket (D-COVERAGE), shared by every input shape.

Decision order: the CUR line-item type first (it states what the line IS), then the usage type for the few charges
that cut across services (network, snapshots, volumes), then the canonical service. Anything not recognised is
UNCLASSIFIED and reported loudly, never guessed. Reasons are structured values, never read back from free text.
"""
from __future__ import annotations

import re

from adapters.aws import compute
from adapters.aws.bill import BillLine, Shape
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
_USAGE_PRICED = {"rekognition", "personalize", "s3", "cloudwatch", "lambda", "sqs", "sns", "kms", "route53", "ses", "secretsmanager", "states",
                 "events", "xray", "cloudtrail", "config", "apigateway", "athena", "glue", "cloudfront", "waf"}
_NOT_RESOURCE_SERVICES = {"support", "supportbusiness", "tax", "marketplace", "edp", "discounts", "refund"}
# Loader-grouped service labels ("AWS Developer/Management Services (misc)") carry no product; these usage types name it.
_USAGE_TYPE_HINTS = (("Build-Min", "codebuild"), ("actionExecutionMinute", "codepipeline"), ("OnDemand-StreamHour", "kinesis"))
_NETWORK_RE = re.compile(r"(DataTransfer-|-AWS-(In|Out)-Bytes$|^AWS-(In|Out)-Bytes$)")
_COMPUTE_PREFIX = ("BoxUsage", "SpotUsage", "HeavyUsage", "CPUCredits", "DedicatedUsage", "Unused")


def _description_driven(line: BillLine, ut: str) -> bool:
    """Console PDFs and some flat exports carry a category label (or nothing) where a usage type should be, with the
    detail in the description. A real usage type has a ':' or '-' and no spaces."""
    if line.shape is Shape.CONSOLE_PDF:
        return True
    return line.shape is Shape.FLAT_6COL and (not ut or " " in ut or (":" not in ut and "-" not in ut))


def classify(line: BillLine) -> tuple[Bucket, str]:
    lt, ut = line.line_type, strip_region_prefix(line.usage_type)
    if lt in _LEDGER or ut.startswith("ComputeSP") or "SavingsPlanNegation" in line.description:
        return Bucket.COMMITMENT_LEDGER, "commitment_ledger"
    if re.search(r"(?:^AWS Credits?\b)|(?:promotional credit)", line.service + " " + line.description, re.I) and not ut:
        return Bucket.ADJUSTMENTS, "adjustment"
    if line.row_id == "P-ADJ":
        return Bucket.ADJUSTMENTS, "pdf_reconciliation_adjustment"
    desc_mode = _description_driven(line, ut)
    if desc_mode and re.search(r"Savings Plan|Reserved Instance|Upfront fee", f"{ut} {line.description}", re.I) \
            and not re.search(r"per On Demand", line.description, re.I):
        return Bucket.COMMITMENT_LEDGER, "commitment_ledger"
    if desc_mode and re.search(r"AWS Marketplace|AWS MP ", f"{ut} {line.description} {line.service}", re.I):
        return Bucket.NOT_A_RESOURCE, "marketplace"
    if lt in _ADJUST:
        return Bucket.ADJUSTMENTS, "adjustment"
    if lt == "Tax" or (not lt and not ut and "tax" in line.description.lower()):
        return Bucket.NOT_A_RESOURCE, "tax"
    if lt == "Fee" or line.billing_entity.lower() == "aws marketplace" or ut.startswith(("SoftwareUsage", "Dollar")):
        return Bucket.NOT_A_RESOURCE, "marketplace" if "marketplace" in line.billing_entity.lower() or \
            ut.startswith("SoftwareUsage") else "not_a_resource"
    pdf = _description_driven(line, ut)
    probe = f"{ut} {line.description}".strip() if pdf else ut
    if not ut and not pdf:
        return (Bucket.ADJUSTMENTS, "adjustment") if line.cost < 0 else (Bucket.UNCLASSIFIED, "unrecognized_usage_type")
    svc = canonical_service(line.service, line.product_code)
    if svc is None:
        svc = next((v for k, v in _USAGE_TYPE_HINTS if k in ut), None)
        if svc is not None:
            return Bucket.USAGE_PRICED, "usage_priced"
    if svc in _NOT_RESOURCE_SERVICES:
        return Bucket.NOT_A_RESOURCE, "not_a_resource"
    if ut.startswith(_NETWORK_PREFIX) or _NETWORK_RE.search(ut) or (pdf and re.search(r"data transfer|NAT ?Gateway|IPv4 address|Bandwidth|DataTransfer", probe, re.I)) or svc in ("datatransfer", "vpc", "elb", "directconnect", "transitgateway", "vpn"):
        return Bucket.NETWORK_TRANSFER, "no_like_for_like_twin"
    if svc in ("ec2", "ebs"):
        if "EBS:VolumeUsage" in ut or "EBS:VolumeP-" in ut or re.fullmatch(r"(gp2|gp3|io1)-storage", ut) or (pdf and re.search(r"provisioned storage", probe, re.I)):
            return Bucket.TWINNABLE, ""
        if "EBS:Snapshot" in ut or (pdf and re.search(r"snapshot", probe, re.I)):
            return Bucket.NO_TWIN_YET, "no_rule_yet"
        kind = compute.line_kind(probe)
        if kind == "box":
            return Bucket.TWINNABLE, ""
        if kind != "other" or ut.startswith(_COMPUTE_PREFIX) or (pdf and re.search(r"running (Linux|Windows|RHEL|SUSE)", probe, re.I)):
            return Bucket.NO_TWIN_YET, f"aws:compute_{kind}" if kind != "other" else "aws:compute_not_modelled"
        return (Bucket.NO_TWIN_YET, "no_rule_yet") if pdf else (Bucket.UNCLASSIFIED, "unrecognized_usage_type")
    if svc in _USAGE_PRICED:
        return Bucket.USAGE_PRICED, "usage_priced"
    if svc is not None:
        return Bucket.NO_TWIN_YET, "no_rule_yet"
    return Bucket.UNCLASSIFIED, "unrecognized_product"
