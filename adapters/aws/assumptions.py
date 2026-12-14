"""AWS assumption register (D-ASSUME, appendix J2). One entry per default the adapter applies to a missing fact.
Wording is shown to the customer in the report's "assumptions used" block."""
from core.assume.register import Assumption, Bias

REGISTRY = {a.id: a for a in (
    Assumption("A-HOURS", "running time of a volume with no start and end timestamps",
               "the whole billed period (hours implied by cost / rate win whenever a cost exists)", Bias.OVERSTATES,
               "overstates part-time resources when no cost is present; a size derived from GB-months is a floor"),
    Assumption("A-BASIS", "cost basis of the line (list price or discounted)",
               "gross before EDP and credits; On-Demand is treated as present only when the implied rate is within 2% of list",
               Bias.UNKNOWN, "plus or minus the private discount where one goes undetected"),
    Assumption("A-PURCHASE", "whether usage was On-Demand or covered by a commitment",
               "a line 10% or more below list is treated as covered and kept out of the headline", Bias.UNDERSTATES,
               "an undetected covered line would overstate the saving"),
    Assumption("A-OS", "operating system and licence of an instance line",
               "Linux with no licence, unless the implied rate says otherwise", Bias.OVERSTATES,
               "about 2x on Windows rows, 5x or more on licensed database rows"),
    Assumption("A-FACTS", "tenancy and deployment of an instance",
               "shared tenancy, single zone", Bias.NEUTRAL, "conservative: dedicated and reserved lines are never twinned"),
    Assumption("A-ENGINE", "engine version and edition of a managed instance",
               "same engine, edition, deployment and licence only; the version is not on a bill, so each twin carries a confirm-the-version caveat",
               Bias.OVERSTATES, "a target class that does not support the running version cannot be used until the engine is upgraded"),
    Assumption("P-NAT-ENDPOINT-SHARE", "share of NAT gateway bytes whose destination is S3 or DynamoDB in the same region",
               "no default: the figure exists only when a value is supplied, and the row names who supplied it", Bias.UNKNOWN,
               "a share set too high overstates the saving; the bill measures the bytes but not their destination"),
    Assumption("P-S3-COLD-FRACTION", "fraction of S3 Standard storage that is infrequently accessed",
               "no default: the figure exists only when a value is supplied, and the row names who supplied it", Bias.UNKNOWN,
               "a fraction set too high overstates the saving; how often data is read is not on a bill"),
    Assumption("A-SIZE", "size of each volume on a flat bill (GB-months only)",
               "a range over every possible volume size; only the floor counts in the headline", Bias.NEUTRAL,
               "the range is shown, never a point"),
)}
