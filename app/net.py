"""Downloads with retries and error messages a person can act on.

Used for everything the planner fetches (game data, map metadata, map images). Only GET requests, nothing personal is sent.
"""
import http.client
import time
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "tarkov-raid-planner (local personal tool)"
RETRIES = 3  # attempts per file; waits 1 s and 2 s in between
_sleep = time.sleep  # replaced in tests


class DownloadError(Exception):
    """A download failed for good. The message is meant to be shown to the user."""


def _explain(url, error):
    host = urllib.parse.urlparse(url).netloc
    if isinstance(error, urllib.error.HTTPError):
        phrase = http.client.responses.get(error.code, "")
        if error.code >= 500:
            return (f"{host} answered HTTP {error.code} {phrase}. The server is probably having a short outage. "
                    "Try again in a minute. Your existing data is kept.")
        return f"{host} answered HTTP {error.code} {phrase} for this file."
    reason = getattr(error, "reason", error)
    return (f"Could not reach {host} ({reason}). Check your internet connection. "
            "A VPN, proxy, firewall or antivirus can also block it.")


def get(url, headers=None, timeout=120, retries=RETRIES):
    """Returns (body bytes, response headers). Retries on server errors, timeouts and connection problems."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    last = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read(), response.headers
        except urllib.error.HTTPError as error:
            last = error
            error.close()  # frees the connection of the error response
            if error.code < 500 and error.code != 429:
                break  # a client error (404, 403, ...) will not get better by trying again
        except (urllib.error.URLError, OSError) as error:  # includes timeouts and refused connections
            last = error
        if attempt < retries - 1:
            _sleep(2 ** attempt)
    raise DownloadError(_explain(url, last))
