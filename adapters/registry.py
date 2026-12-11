"""Every adapter's signatures and routes in one place. Core takes these as arguments and never imports an adapter."""
from adapters.aws import routes as aws_routes, signatures as aws_sig
from adapters.azure import signatures as azure_sig
from adapters.gcp import signatures as gcp_sig
from adapters.oci import signatures as oci_sig

SIGNATURES = (*aws_sig.SIGNATURES, *gcp_sig.SIGNATURES, *azure_sig.SIGNATURES, *oci_sig.SIGNATURES)
ROUTES = {**aws_routes.SUPPORTED_ROUTES}
