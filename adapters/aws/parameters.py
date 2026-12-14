"""AWS numeric assumption parameters. No defaults: a lever that needs one produces no figure until a value is supplied (see core/assume/parameters.py).

Domain: share / fraction in [0, 1]. The meaning is spelled out so that a customer, an operator and a researcher read the number the same way.
"""
from decimal import Decimal as D

from core.assume.parameters import Parameter

REGISTRY = {p.id: p for p in (
    Parameter("nat_gateway_endpoint_share", "Share of NAT gateway bytes that go to S3 or DynamoDB in the same region", "share", D(0), D(1),
              "Of the GB the NAT gateways processed in the scope, the fraction whose destination is Amazon S3 or Amazon DynamoDB IN THE SAME REGION as the "
              "gateway. That traffic could use a free gateway endpoint instead (AWS: 'There is no additional charge for using gateway endpoints'); traffic to "
              "other regions or other services cannot. 0 = none, 1 = all."),
    Parameter("s3_cold_fraction", "Fraction of S3 Standard storage that is infrequently accessed", "fraction", D(0), D(1),
              "Of the GB-months of S3 Standard storage in the scope, the fraction held in objects that are read rarely enough (and are large and long-lived "
              "enough: 128 KB or more, 30 days or more) for Standard-IA to cost less than Standard once its retrieval fee is counted. 0 = none, 1 = all."),
)}
