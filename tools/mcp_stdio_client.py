#!/usr/bin/env python3
"""Minimal MCP stdio client: initialize, list tools, and call get_system_info.

This is a protocol smoke-test client. It intentionally does not expose arbitrary
command execution or pass GitHub secrets to the MCP server.
"""
import json
import os
import subprocess
import sys
import time

ROOT = os.environ.get("GITHUB_WORKSPACE", os.getcwd())
SERVER_CMD = [
    "terminalbridge", "serve",
    "--root", ROOT,
    "--approval-mode", "always",
    "--allowed-program", "git", "rg", "node", "npm",
    "--denied-program", "curl", "wget",
    "--timeout", "30000",
    "--max-output", "200000",
    "--max-file", "1000000",
]
proc = subprocess.Popen(
    SERVER_CMD, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    stderr=subprocess.PIPE, text=True, bufsize=1,
)
next_id = 1

def send(message):
    proc.stdin.write(json.dumps(message, separators=(",", ":")) + "\n")
    proc.stdin.flush()

def response_for(request_id, timeout=30):
    # stdout is MCP JSON-RPC only; ignore unrelated lines defensively.
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        line = proc.stdout.readline()
        if not line:
            err = proc.stderr.read()
            raise RuntimeError(f"MCP server exited before response. stderr: {err[-4000:]}")
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if msg.get("id") == request_id:
            if "error" in msg:
                raise RuntimeError(f"MCP JSON-RPC error: {msg['error']}")
            return msg.get("result", {})
    raise TimeoutError(f"Timed out waiting for MCP response id={request_id}")

def request(method, params=None):
    global next_id
    request_id = next_id
    next_id += 1
    send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}})
    return response_for(request_id)

try:
    init = request("initialize", {
        "protocolVersion": "2025-03-26",
        "capabilities": {},
        "clientInfo": {"name": "mcp-channel-ci-client", "version": "0.1.0"},
    })
    print("MCP initialize: OK")
    print("Protocol version:", init.get("protocolVersion", "unspecified"))
    print("Server info:", json.dumps(init.get("serverInfo", {}), ensure_ascii=False))

    send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
    tools_result = request("tools/list")
    tools = tools_result.get("tools", [])
    print(f"tools/list: OK ({len(tools)} tools)")
    for tool in tools:
        print("-", tool.get("name", "(unnamed)"), "—", tool.get("description", "")[:180])

    info_tool = next((t for t in tools if t.get("name") == "get_system_info"), None)
    if not info_tool:
        raise RuntimeError("Server did not advertise get_system_info; protocol test cannot continue.")
    result = request("tools/call", {"name": "get_system_info", "arguments": {}})
    if result.get("isError"):
        raise RuntimeError("get_system_info returned isError=true: " + json.dumps(result, ensure_ascii=False))
    print("tools/call get_system_info: OK")
    print(json.dumps(result.get("content", []), ensure_ascii=False, indent=2))
    print("MCP client smoke test passed.")
finally:
    try:
        proc.stdin.close()
    except Exception:
        pass
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
