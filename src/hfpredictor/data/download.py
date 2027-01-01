"""Fetch a small public file. Nothing about the user is sent."""

import http.client
import os
import ssl
import urllib.request

from hfpredictor.data.connect import HTTPSHandler

_BUNDLES = (
    "/etc/ssl/certs/ca-certificates.crt",  # Debian, Ubuntu, Arch
    "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",  # Fedora
    "/etc/pki/tls/certs/ca-bundle.crt",  # older Fedora
    "/etc/ssl/ca-bundle.pem",  # openSUSE
    "/etc/ssl/cert.pem",
)
_MAX_BYTES = 5_000_000
USER_AGENT = "hf-client/1.0"  # some servers refuse Python's own name


def download(url: str, last_bytes: int = 0, max_bytes: int = _MAX_BYTES) -> bytes:
    """Raises OSError, or ValueError if the file is far too large.

    With `last_bytes`, only the end is asked for, but a server may send it all.
    """
    headers = {"User-Agent": USER_AGENT}
    if last_bytes:
        headers["Range"] = f"bytes=-{last_bytes}"
    request = urllib.request.Request(url, headers=headers)
    try:
        opener = urllib.request.build_opener(HTTPSHandler(context=_certificates()))
        with opener.open(request, timeout=15) as reply:
            content = reply.read(max_bytes + 1)
    except http.client.HTTPException as error:  # such as a connection that broke off
        raise OSError(f"the download failed: {error!r}") from error
    if len(content) > max_bytes:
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
