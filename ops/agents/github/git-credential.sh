#!/usr/bin/env bash
# Git credential helper for the agents' clone: answers `get` for https://github.com with the
# machine account's token from the secrets file. launch.sh setup configures it on the clone,
# so every agent worktree pushes as the machine account. It never stores or erases anything.
set -euo pipefail

[[ "${1:-}" == "get" ]] || exit 0
protocol="" host=""
while IFS= read -r line && [[ -n "$line" ]]; do
  case "$line" in
    protocol=*) protocol="${line#protocol=}" ;;
    host=*) host="${line#host=}" ;;
  esac
done
[[ "$protocol" == "https" && "$host" == "github.com" ]] || exit 0

env_file="${PMJ_CONFIG_DIR:-$HOME/.config/pmj-agents}/.env"
token="$(sed -n 's/^GH_TOKEN=//p' "$env_file" 2>/dev/null | tail -n 1 || true)"
[[ -n "$token" ]] || exit 0
printf 'username=x-access-token\npassword=%s\n' "$token"
