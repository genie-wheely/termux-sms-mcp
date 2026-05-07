# Termux SMS MCP Server

MCP server that exposes Android SMS tools from Termux:API to AI agents like Hermes.

No more piping `termux-sms-list` through shell scripts. No token waste from stale messages. Just clean, discoverable tools.

## Tools

| Tool | What it does |
|------|-------------|
| `sms_list` | List SMS messages with filters (type, read status, address) |
| `sms_send` | Send an SMS |
| `sms_unread` | Get unread inbox messages with automatic dedup — never the same message twice |
| `sms_device_info` | Carrier, network, SIM state |
| `sms_reset_tracking` | Clear the dedup tracking file |

## Install

### 1. Requirements

```bash
pkg install python termux-api
pip install mcp
```

### 2. Clone

```bash
git clone https://github.com/genie-wheely/termux-sms-mcp.git ~/termux-sms-mcp
```

### 3. Register with Hermes Agent

Add to `~/.hermes/config.yaml`:

```yaml
mcp_servers:
  termux-sms:
    command: "python3"
    args: ["/data/data/com.termux/files/home/termux-sms-mcp/server.py"]
```

Restart Hermes Agent (or gateway: `sv restart hermes-gateway`). On startup it discovers all 5 tools automatically.

### 4. Verify

Ask Hermes: "Check my unread SMS" — it should call `sms_unread` directly.

Or check startup logs:
```
MCP server 'termux-sms' connected successfully (5 tools)
```

## Architecture

```
Hermes Agent
  └─ MCP Client (built-in)
       └─ stdio → server.py
            ├─ sms_list → termux-sms-list
            ├─ sms_send → termux-sms-send
            ├─ sms_unread → termux-sms-list + dedup
            ├─ sms_device_info → termux-telephony-deviceinfo
            └─ sms_reset_tracking → clear ~/.hermes/sms_seen_ids.txt
```

The server is stateless except for the dedup tracking file (`~/.hermes/sms_seen_ids.txt`). Each tool call spawns a `termux-*` subprocess and returns the result.

## Token efficiency

`sms_unread` only returns messages that are:
1. Unread in the Android SMS database (`read == 0`)
2. Haven't been returned before (tracked by `_id`)

First call: 3 new verification codes. Second call: empty. Messages stay on the phone, untouched.

Contrast with calling `termux-sms-list` directly — would dump your entire SMS history every time.

## Not in the gateway

This runs as an MCP server — completely separate from the Hermes gateway. The gateway handles messaging platforms (WhatsApp, Telegram). SMS tools are discovered through MCP, not baked into any platform adapter.

## Privacy

- Phone number is never exposed in tool output (Hermes redacts it)
- Sender addresses in SMS are returned as-is from the Android database
- Dedup tracking file contains only message ID numbers, no message content
- No data leaves the device — everything runs locally
