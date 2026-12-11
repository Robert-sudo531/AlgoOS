"""Wait for the local bind address / upstream API without exposing credentials."""

import os
import socket
import sys
import time
import urllib.parse
import urllib.request


def main():
    phase = sys.argv[1]
    if phase not in {"pre", "post"}:
        raise ValueError("expected pre or post")
    timeout = int(os.environ.get("DJ_READY_TIMEOUT", "180"))
    if not 1 <= timeout <= 600:
        raise ValueError("invalid readiness timeout")
    deadline = time.monotonic() + timeout
    address = os.environ.get("DJ_BIND_IP", "") if phase == "pre" else ""
    url = os.environ.get("DJ_WAIT_URL" if phase == "pre" else "DJ_READY_URL", "")
    if url:
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme not in {"http", "https"} or parsed.username or parsed.password:
            raise ValueError("readiness URL must have no credentials")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    while True:
        try:
            if address:
                family = socket.AF_INET6 if ":" in address else socket.AF_INET
                with socket.socket(family, socket.SOCK_STREAM) as probe:
                    probe.bind((address, 0))
            if url:
                with opener.open(url, timeout=3) as response:
                    if response.status != 200:
                        raise OSError("HTTP endpoint is not ready")
            print("DOMjudge readiness condition met: " + phase)
            return
        except OSError:
            if time.monotonic() >= deadline:
                raise TimeoutError("DOMjudge node readiness timed out; check address and API") from None
            time.sleep(1)


if __name__ == "__main__":
    main()
