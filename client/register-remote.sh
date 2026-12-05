#!/bin/zsh
# Register the iPad-control MCP of another Mac (over the tailnet, HTTP + bearer token) in this machine's Claude Code.
#   client/register-remote.sh [name]
# Config (env or ~/.config/ipad-control/remote.env, private):
#   IPAD_REMOTE_URL        e.g. http://<tailnet-ip-of-the-mac>:8765/mcp   (required)
#   IPAD_REMOTE_TOKEN_CMD  a command that prints the bearer token on stdout (required): your secret store's read command
# The token is handed to `claude mcp add` and never printed. It ends up in ~/.claude.json: that file is as secret as the token.
set -eu -o pipefail
[ -f "${IPAD_REMOTE_CONF:-$HOME/.config/ipad-control/remote.env}" ] && source "${IPAD_REMOTE_CONF:-$HOME/.config/ipad-control/remote.env}"
URL=${IPAD_REMOTE_URL:?set IPAD_REMOTE_URL (see header)}; CMD=${IPAD_REMOTE_TOKEN_CMD:?set IPAD_REMOTE_TOKEN_CMD (see header)}
NAME=${1:-ipad-remote}
TOK=$(eval "$CMD" | tr -d '\r\n')
[ ${#TOK} -ge 32 ] || { echo "could not read the token" >&2; exit 1; }
curl -fsS -m 8 "${URL%/mcp}/healthz" >/dev/null || { echo "server not reachable at $URL (tailnet grant, server running?)" >&2; exit 1; }
claude mcp remove "$NAME" --scope user >/dev/null 2>&1 || true
claude mcp add --transport http --scope user "$NAME" "$URL" --header "Authorization: Bearer $TOK" >/dev/null
echo "registered $NAME -> $URL (token not shown)"
