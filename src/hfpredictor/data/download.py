"""Fetch a small public file. Nothing about the user is sent."""

import os
import ssl
import urllib.request

_BUNDLES = (
    "/etc/ssl/certs/ca-certificates.crt",  # Debian, Ubuntu, Arch
    "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",  # Fedora
    "/etc/pki/tls/certs/ca-bundle.crt",  # older Fedora
    "/etc/ssl/ca-bundle.pem",  # openSUSE
    "/etc/ssl/cert.pem",
)
_MAX_BYTES = 5_000_000


def download(url: str, last_bytes: int = 0) -> bytes:
    """Raises OSError, or ValueError if the file is far too large.

    With `last_bytes`, only the end is asked for, but a server may send it all.
    """
    headers = {"Range": f"bytes=-{last_bytes}"} if last_bytes else {}
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=15, context=_certificates()) as reply:
        content = reply.read(_MAX_BYTES + 1)
    if len(content) > _MAX_BYTES:
        raise ValueError("The downloaded file is far larger than expected")
    return content


def _certificates() -> ssl.SSLContext:
    """A packaged program looks where the build system kept its certificates.

    Other Linux systems keep them elsewhere, so add the first bundle found.
    """
    context = ssl.create_default_context()
    for bundle in _BUNDLES:
        if os.path.isfile(bundle):
            context.load_verify_locations(bundle)
            break
    return context
