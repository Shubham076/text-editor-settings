#!/usr/bin/env python3
"""
The Sublime tools' stdio MCP server, as an agent starts it: each JSON-RPC
line on stdin is POSTed to the MCP server running inside Sublime (ACP
package, core/tools.py) and its reply printed on stdout.  The port and the
token come from ACP_SUBLIME_PORT and ACP_SUBLIME_TOKEN.

Standard library only: it runs under whatever python3 the agent finds.
(It lives in bin/ so Sublime does not load it as a plugin.)
"""
import json
import os
import sys
import urllib.error
import urllib.request

URL = "http://127.0.0.1:{}/mcp".format(os.environ.get("ACP_SUBLIME_PORT", "0"))
TOKEN = os.environ.get("ACP_SUBLIME_TOKEN", "")


def forward(line: str) -> None:
    req = urllib.request.Request(URL, data=line.encode("utf-8"),
                                 headers={"Content-Type": "application/json", "X-ACP-Token": TOKEN})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read().decode("utf-8")
    except (urllib.error.URLError, OSError) as e:
        try:
            rid = json.loads(line).get("id")
        except ValueError:
            rid = None
        if rid is None:
            return
        body = json.dumps({"jsonrpc": "2.0", "id": rid,
                           "error": {"code": -32603, "message": "Sublime is not reachable: {}".format(e)}})
    if body.strip():
        sys.stdout.write(body.strip() + "\n")
        sys.stdout.flush()


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if line:
            forward(line)


if __name__ == "__main__":
    main()
