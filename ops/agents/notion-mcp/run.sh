#!/usr/bin/env bash
# Starts Notion's MCP server (pinned in package.json) as the "PMJ agents" integration.
# Claude Code runs this over stdio for agents with `notion = true` in agents.toml.
# The token is read here from the secrets file, so no Claude Code config file holds it.
# stdout is the MCP transport: messages go to stderr.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
env_file="${PMJ_CONFIG_DIR:-$HOME/.config/pmj-agents}/.env"
server="$here/node_modules/@notionhq/notion-mcp-server/bin/cli.mjs"

token="$(sed -n 's/^NOTION_TOKEN=//p' "$env_file" 2>/dev/null | tail -n 1 || true)"
if [[ -z "$token" ]]; then
  printf 'notion-mcp: no NOTION_TOKEN in %s\n' "$env_file" >&2
  exit 1
fi
if [[ ! -f "$server" ]]; then
  printf 'notion-mcp: server not installed; run launch.sh setup\n' >&2
  exit 1
fi

export NOTION_TOKEN="$token"
exec bun "$server"
