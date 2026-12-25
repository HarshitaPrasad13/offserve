"""Which certificates the control plane trusts when it calls the gateway (Phase 5 step 6).

The stack's services use certificates from a local CA (certs/ca.crt, made by ./dev.sh). Given
that file, only certificates it signed are trusted, and the name is always checked. Without
one, the system's usual trust store is used. Checks are never turned off.
"""

import ssl


def verify_with(ca_file: str) -> ssl.SSLContext | bool:
    """What to give httpx as `verify`: a context trusting only `ca_file`, or True."""
    if not ca_file:
        return True
    return ssl.create_default_context(cafile=ca_file)
