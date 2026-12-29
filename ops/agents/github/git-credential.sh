#!/usr/bin/env bash
# Git credential helper for the agents' clone: answers `get` for https://github.com with a
# one-hour token of the agents' GitHub App. launch.sh setup configures it on the clone, so
# every agent worktree pushes as the App. It never stores or erases anything.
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

dir="${PMJ_CONFIG_DIR:-$HOME/.config/pmj-agents}/github-app"
[[ -s "$dir/app.json" ]] || exit 0
# From this folder, so bun doesn't load a .env or bunfig.toml of the agent's worktree.
cd "$(dirname "${BASH_SOURCE[0]}")"
token="$(bun app.ts token --dir "$dir")" || exit 0
[[ -n "$token" ]] || exit 0
printf 'username=x-access-token\npassword=%s\n' "$token"
