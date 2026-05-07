#!/usr/bin/env python3
"""Termux SMS MCP Server — expose Android SMS tools via Model Context Protocol.

Tools:
  sms_list          — List SMS messages (filter by type, read status, address)
  sms_send          — Send an SMS message
  sms_unread        — Get unread inbox SMS with automatic dedup tracking
  sms_device_info   — Get telephony device info (carrier, network, SIM)
  sms_reset_tracking — Reset the dedup tracking file

Configure in ~/.hermes/config.yaml:
  mcp_servers:
    termux-sms:
      command: "python3"
      args: ["/data/data/com.termux/files/home/termux-sms-mcp/server.py"]
"""

import json
import subprocess
from pathlib import Path

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

TRACK_FILE = Path.home() / ".hermes" / "sms_seen_ids.txt"


def load_seen():
    try:
        text = TRACK_FILE.read_text().strip()
        return set(text.split(",")) if text else set()
    except FileNotFoundError:
        return set()


def save_seen(ids):
    TRACK_FILE.parent.mkdir(parents=True, exist_ok=True)
    TRACK_FILE.write_text(",".join(sorted(ids, key=int)))


def run_termux(cmd, timeout=10):
    """Run a termux command and return parsed JSON or error dict."""
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        return {"error": result.stderr.strip() or "command failed", "exit_code": result.returncode}
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return {"raw": result.stdout.strip()}


# ── MCP Server ────────────────────────────────────────────────────────

server = Server("termux-sms")

TOOLS = [
    Tool(
        name="sms_list",
        description="List SMS messages from the Android device. Use sms_unread instead for polling new messages.",
        inputSchema={
            "type": "object",
            "properties": {
                "message_type": {
                    "type": "string",
                    "enum": ["inbox", "sent", "draft", "outbox", "all"],
                    "description": "Type of messages to return",
                },
                "unread_only": {
                    "type": "boolean",
                    "description": "Only return unread messages (default: true, saves tokens)",
                },
                "address": {
                    "type": "string",
                    "description": 'Filter by sender (e.g. "Google", "+358...")',
                },
                "limit": {
                    "type": "integer",
                    "description": "Max messages to return (1-50, default: 10)",
                },
            },
        },
    ),
    Tool(
        name="sms_send",
        description="Send an SMS message from the Android device.",
        inputSchema={
            "type": "object",
            "properties": {
                "number": {
                    "type": "string",
                    "description": "Recipient phone number in international format (+358...)",
                },
                "text": {
                    "type": "string",
                    "description": "Message body text",
                },
                "sim_slot": {
                    "type": "integer",
                    "description": "SIM slot for dual-SIM devices (1 or 2, default: 0 = auto)",
                },
            },
            "required": ["number", "text"],
        },
    ),
    Tool(
        name="sms_unread",
        description="Get unread inbox SMS that haven't been seen yet. Uses local dedup — each message ID is only returned once. Never deletes messages. This is the primary tool for reading new messages.",
        inputSchema={
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "Max messages to return (1-50, default: 10)",
                },
            },
        },
    ),
    Tool(
        name="sms_device_info",
        description="Get Android telephony device info — carrier name, network type, SIM state, country.",
        inputSchema={
            "type": "object",
            "properties": {},
        },
    ),
    Tool(
        name="sms_reset_tracking",
        description="Reset the unread SMS dedup tracking. Next sms_unread call will return all unread messages again.",
        inputSchema={
            "type": "object",
            "properties": {},
        },
    ),
]


@server.list_tools()
async def handle_list_tools(request):
    return TOOLS


@server.call_tool()
async def handle_call_tool(name: str, arguments: dict):
    if name == "sms_list":
        return await _sms_list(arguments)
    elif name == "sms_send":
        return await _sms_send(arguments)
    elif name == "sms_unread":
        return await _sms_unread(arguments)
    elif name == "sms_device_info":
        return await _sms_device_info(arguments)
    elif name == "sms_reset_tracking":
        return await _sms_reset_tracking(arguments)
    else:
        return [TextContent(type="text", text=f"Unknown tool: {name}")]


async def _sms_list(args):
    msg_type = args.get("message_type", "inbox")
    unread_only = args.get("unread_only", True)
    address = args.get("address", "")
    limit = max(1, min(args.get("limit", 10), 50))

    type_map = {
        "all": "0", "inbox": "1", "sent": "2",
        "draft": "3", "outbox": "4",
    }
    type_num = type_map.get(msg_type, "1")

    parts = [f"type == {type_num}"]
    if unread_only:
        parts.append("read == 0")
    if address:
        escaped = address.replace("'", "''")
        parts.append(f"address == '{escaped}'")

    selection = " and ".join(parts)
    result = run_termux([
        "termux-sms-list",
        "--message-selection", selection,
        "-l", str(limit),
    ], timeout=10)

    return [TextContent(type="text", text=json.dumps(result, indent=2, ensure_ascii=False))]


async def _sms_send(args):
    number = args["number"]
    text = args["text"]
    sim_slot = args.get("sim_slot", 0)

    cmd = ["termux-sms-send", "-n", number]
    if sim_slot > 0:
        cmd.extend(["-s", str(sim_slot)])
    cmd.append(text)

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    if result.returncode != 0:
        return [TextContent(type="text", text=json.dumps({"success": False, "error": result.stderr.strip()}))]
    return [TextContent(type="text", text=json.dumps({"success": True, "message": f"SMS sent to {number}"}))]


async def _sms_unread(args):
    limit = max(1, min(args.get("limit", 10), 50))

    all_msgs = run_termux([
        "termux-sms-list",
        "--message-selection", "read == 0 and type == 1",
        "-l", str(limit),
    ], timeout=10)

    if isinstance(all_msgs, dict) and "error" in all_msgs:
        return [TextContent(type="text", text=json.dumps(all_msgs))]

    if not isinstance(all_msgs, list):
        return [TextContent(type="text", text=json.dumps({"messages": [], "note": "no unread messages"}))]

    seen = load_seen()
    new = [m for m in all_msgs if str(m["_id"]) not in seen]

    if new:
        seen.update(str(m["_id"]) for m in new)
        save_seen(seen)

    return [TextContent(type="text", text=json.dumps({
        "messages": new,
        "new_count": len(new),
        "tracked_total": len(seen),
    }, indent=2, ensure_ascii=False))]


async def _sms_device_info(args):
    result = run_termux(["termux-telephony-deviceinfo"], timeout=5)
    return [TextContent(type="text", text=json.dumps(result, indent=2, ensure_ascii=False))]


async def _sms_reset_tracking(args):
    save_seen(set())
    return [TextContent(type="text", text=json.dumps({"success": True, "message": "Tracking reset"}))]


# ── Entry Point ───────────────────────────────────────────────────────

async def main():
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
