"""Small bounded HTTPS JSON client. Provider responses never enter application logs."""
import json
import ssl
import time
from urllib.request import Request, build_opener, HTTPSHandler, HTTPRedirectHandler


class ProviderError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_json(url, *, method="GET", headers=None, body=None, form=None, ca_bundle=""):
    context = ssl.create_default_context()
    if ca_bundle:
        context.load_verify_locations(cafile=ca_bundle)
    opener = build_opener(HTTPSHandler(context=context), NoRedirect())
    data = form
    outgoing = dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode()
        outgoing["Content-Type"] = "application/json"
    started = time.monotonic()
    try:
        with opener.open(Request(url, data=data, method=method, headers=outgoing), timeout=12) as response:
            result = bytearray()
            while True:
                block = response.read(8192)
                if not block:
                    break
                result.extend(block)
                if len(result) > 262144 or time.monotonic() - started > 35:
                    raise ProviderError("PROVIDER_RESPONSE_LIMIT")
            return json.loads(result)
    except Exception:
        raise ProviderError("PROVIDER_UNAVAILABLE") from None
