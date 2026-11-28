#!/usr/bin/env python3
"""Minimal MCP server exposing avqa as a single tool: check_video.

Dependency-free: speaks JSON-RPC 2.0 over stdio, newline-delimited, which is
what MCP stdio transport does. It is deliberately small so that an agent can
read the whole thing before letting it gate a publish step.

Register it with a client (Claude Desktop / any MCP host):

    {"mcpServers": {"avqa": {"command": "python3",
      "args": ["/abs/path/to/examples/mcp_server.py"]}}}

Tool: check_video(path, lufs=-16, gap_max=4.5)
Returns the avqa JSON report plus a one-line verdict.
"""
import json
import subprocess
import sys

TOOL = {
    "name": "check_video",
    "description": ("Run avqa on a finished video/audio file and return the quality gate "
                    "report. ok=false means the file must not be published."),
    "inputSchema": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "absolute path to the media file"},
            "lufs": {"type": "number", "default": -16.0},
            "gap_max": {"type": "number", "default": 4.5},
        },
        "required": ["path"],
    },
}


def check_video(args):
    cmd = [sys.executable, "-m", "avqa.cli", args["path"], "--json"]
    if "lufs" in args:
        cmd += ["--lufs", str(args["lufs"])]
    if "gap_max" in args:
        cmd += ["--gap-max", str(args["gap_max"])]
    p = subprocess.run(cmd, capture_output=True, text=True)
    try:
        report = json.loads(p.stdout)
    except Exception:
        report = {"ok": False, "raw_stdout": p.stdout[-2000:], "stderr": p.stderr[-2000:]}
    report["exit_code"] = p.returncode
    report["verdict"] = "PASS — safe to publish" if p.returncode == 0 else "FAIL — do not publish"
    return report


def reply(mid, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": mid}
    if error is not None:
        msg["error"] = error
    else:
        msg["result"] = result
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            continue
        mid, method = req.get("id"), req.get("method")
        if method == "initialize":
            reply(mid, {"protocolVersion": "2025-06-18",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "avqa", "version": "0.1.0"}})
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            reply(mid, {"tools": [TOOL]})
        elif method == "tools/call":
            params = req.get("params") or {}
            if params.get("name") != "check_video":
                reply(mid, error={"code": -32602, "message": "unknown tool"})
                continue
            report = check_video(params.get("arguments") or {})
            reply(mid, {"content": [{"type": "text", "text": json.dumps(report, indent=2)}],
                        "isError": not report.get("ok", False)})
        elif mid is not None:
            reply(mid, error={"code": -32601, "message": f"method not found: {method}"})


if __name__ == "__main__":
    main()
