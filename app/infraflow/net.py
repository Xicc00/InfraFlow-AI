"""Outgoing HTTP(S) requests — the AI providers, chat apps, payments, single sign-on, S3, exchange rates, webhooks — go
through urlopen() here, which refuses every scheme but http and https (file:, ftp:, custom ones) before urllib sees
the address, so a URL from settings or from another system can never read a local file."""
import urllib.parse
import urllib.request


def urlopen(req, timeout):
    url = req.full_url if isinstance(req, urllib.request.Request) else str(req)
    if urllib.parse.urlsplit(url).scheme.lower() not in ("http", "https"):
        raise ValueError(f"only http and https addresses can be opened, not {url[:40]!r}")
    return urllib.request.urlopen(req, timeout=timeout)  # nosec B310 # the scheme is checked above
