# roborock-mcp

Unofficial [MCP](https://modelcontextprotocol.io) server for Roborock vacuums.
This fork of [holger1411/roborock-mcp](https://github.com/holger1411/roborock-mcp)
by Holger Koenemann adds B01 Q7 support alongside V1. It uses
[python-roborock](https://github.com/Python-roborock/python-roborock)
and runs over stdio with Codex, Claude Code and other MCP clients.

## Supported devices

- **B01 Q7** (including Roborock Q8, model `roborock.vacuum.sc05`).
  Status, active map rooms, cleaning history and consumables were verified
  on an sc05 via cloud MQTT. Network fields are reported as received.
  Do not assume RSSI is signed dBm. Start, pause, stop, dock and room
  cleaning are implemented but have not been tested on hardware.
  Resume is unavailable. Room cleaning requires unambiguous room names.
- **V1** retains upstream support, including resume. The upstream author
  tested a QV 35A.
- B01 Q10 and A01 are not supported. Check the protocol, since retail
  names vary by region.

## Tools

| Tool | Purpose |
|---|---|
| `roborock_get_status` | State, battery, active job, errors |
| `roborock_clean` | start / stop / pause / resume / dock / clean specific rooms |
| `roborock_get_rooms` | Mapped rooms (ids + names) |
| `roborock_get_history` | Lifetime stats + recent cleanings |
| `roborock_get_maintenance` | Remaining life of consumables |

## Setup

Use Python 3.12+ and a Roborock app account.

```bash
git clone https://github.com/fedorlabs/roborock-mcp && cd roborock-mcp
python3 -m venv .venv
.venv/bin/pip install .
```

Set your Roborock account email (the one used in the Roborock app):

```bash
export ROBOROCK_EMAIL=you@example.com
```

### One-time login (2FA)

Roborock requires an email confirmation code for new API clients:

```bash
PYTHONPATH=src .venv/bin/python -m roborock_mcp.login
```

Enter the code Roborock emails you. The session is cached at
`~/.config/roborock-mcp/userdata.json` (override with `ROBOROCK_CACHE_DIR`);
the server never logs in by itself after that. If `ROBOROCK_PASSWORD` is set,
a plain password login is attempted first and the code flow is only used as
fallback.

### Codex

From the repository directory after login, using the default cache:

```bash
codex mcp add roborock --env ROBOROCK_EMAIL="$ROBOROCK_EMAIL" -- "$PWD/.venv/bin/python" -m roborock_mcp
```

If you set a custom cache directory, also pass
`--env ROBOROCK_CACHE_DIR="$ROBOROCK_CACHE_DIR"` before the standalone
`--`. Keep the session file private. Start a new session and ask for the
vacuum status to check connectivity without moving the robot.

### Claude Code

Add to `.mcp.json` in your project (or `~/.claude.json`):

```json
{
  "mcpServers": {
    "roborock": {
      "command": "/path/to/roborock-mcp/.venv/bin/python",
      "args": ["-m", "roborock_mcp"],
      "env": {
        "ROBOROCK_EMAIL": "you@example.com",
        "PYTHONPATH": "/path/to/roborock-mcp/src"
      }
    }
  }
}
```

### Claude Desktop

Same block in `claude_desktop_config.json` (Settings → Developer → Edit
Config).

## Notes

- V1 prefers LAN and can fall back to cloud MQTT. B01 Q7 requires cloud access.
- Read tools are safe; `roborock_clean` physically moves the robot.
- Verify your setup end-to-end (read-only):
  `PYTHONPATH=src .venv/bin/python scripts/smoke_test.py`
- Multiple vacuums on one account: pass `device_name` to any tool.

## Development

```bash
.venv/bin/pip install ".[dev]"
.venv/bin/python -m pytest tests
```

Tests run fully offline against synthetic fakes; the smoke test script is the
only thing that talks to the real account.

## License

[MIT](LICENSE)
