#!/usr/bin/env bash
# Pick Ma Job agent team launcher. Runs in WSL as the agent user (see README.md).
#
#   launch.sh setup [--telegram-user-id ID]   check tools, store the human's Telegram id,
#                                             install the Telegram plugin and Notion's MCP
#                                             server, create worktrees
#   launch.sh set-token <name>                store an agent's bot token (input hidden)
#   launch.sh start [--hold] [name...]        start agents (all by default) in tmux
#   launch.sh stop [name...]                  stop agents (all by default)
#   launch.sh restart [--hold] [name...]      stop, then start
#   launch.sh status                          one line per agent
#   launch.sh attach                          open the tmux session
#
# Paths can be changed with PMJ_REPO, PMJ_AGENTS_DIR, PMJ_SLOTS_DIR, PMJ_CONFIG_DIR,
# PMJ_ROSTER, PMJ_TMUX_SESSION and PMJ_AGENTS_REF (the commit agents' worktrees check out).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="${PMJ_REPO:-$HOME/pmj/repo}"
AGENTS_DIR="${PMJ_AGENTS_DIR:-$HOME/pmj/agents}"
SLOTS_DIR="${PMJ_SLOTS_DIR:-$HOME/pmj/slots}"
CONFIG_DIR="${PMJ_CONFIG_DIR:-$HOME/.config/pmj-agents}"
ROSTER="${PMJ_ROSTER:-$SCRIPT_DIR/agents.toml}"
SESSION="${PMJ_TMUX_SESSION:-pmj-agents}"
REF="${PMJ_AGENTS_REF:-origin/master}"

PLUGIN="telegram@claude-plugins-official"
CHANNEL="plugin:$PLUGIN"
TG_DIR="$CONFIG_DIR/telegram"
RUN_DIR="$CONFIG_DIR/run"
USER_ID_FILE="$CONFIG_DIR/telegram-user-id"
ROSTER_PY="$SCRIPT_DIR/lib/roster.py"
RULES_TEMPLATE="$SCRIPT_DIR/prompts/team-rules.md"
CLAUDE_DIR="$SCRIPT_DIR/claude"
HOOKS_DIR="$SCRIPT_DIR/hooks"
ENV_FILE="$CONFIG_DIR/.env"
NOTION_DIR="$SCRIPT_DIR/notion-mcp"
NOTION_SERVER="$NOTION_DIR/node_modules/@notionhq/notion-mcp-server/bin/cli.mjs"
START_PROMPT='Start now: follow the steps under "On every start" in your team rules.'

die() { printf 'launch.sh: %s\n' "$*" >&2; exit 1; }
say() { printf '%s\n' "$*"; }

need() {
  local cmd
  for cmd in "$@"; do
    command -v "$cmd" >/dev/null 2>&1 || die "'$cmd' is not installed or not on PATH"
  done
}

# Roster lines: name<TAB>display<TAB>skill<TAB>role<TAB>notion<TAB>github (yes|no)
roster_lines() { python3 "$ROSTER_PY" list "$ROSTER"; }

roster_line() {
  local name="$1" line
  while IFS= read -r line; do
    if [[ "${line%%$'\t'*}" == "$name" ]]; then
      printf '%s\n' "$line"
      return 0
    fi
  done < <(roster_lines)
  return 1
}

# Sets TARGETS to the names given on the command line, or to every agent in the roster.
# Runs in the main shell, so a bad name stops the script.
TARGETS=()
resolve_targets() {
  local name
  TARGETS=()
  if (($# == 0)); then
    mapfile -t TARGETS < <(roster_lines | cut -f1)
    ((${#TARGETS[@]})) || die "no agents in $ROSTER, or the roster is invalid"
    return
  fi
  for name in "$@"; do
    roster_line "$name" >/dev/null || die "no agent named '$name' in $ROSTER"
    TARGETS+=("$name")
  done
}

telegram_user_id() {
  [[ -s "$USER_ID_FILE" ]] || die "no Telegram user id stored; run: launch.sh setup"
  local id
  id="$(<"$USER_ID_FILE")"
  [[ "$id" =~ ^[0-9]{1,20}$ ]] || die "$USER_ID_FILE does not hold a numeric id"
  printf '%s' "$id"
}

window_target() { printf '%s:=%s' "$SESSION" "$1"; }

# running | dead | none
window_state() {
  local dead
  if ! dead="$(tmux list-panes -t "$(window_target "$1")" -F '#{pane_dead}' 2>/dev/null)"; then
    printf 'none'
  elif [[ "$dead" == "1" ]]; then
    printf 'dead'
  else
    printf 'running'
  fi
}

# up when the Telegram plugin's poller for this agent's bot is alive
bot_state() {
  local pid_file="$TG_DIR/$1/bot.pid" pid
  [[ -s "$pid_file" ]] || { printf 'down'; return; }
  pid="$(<"$pid_file")"
  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null \
      && ps -p "$pid" -o args= 2>/dev/null | grep -q 'server.ts'; then
    printf 'up'
  else
    printf 'down'
  fi
}

has_notion_token() { grep -q '^NOTION_TOKEN=.' "$ENV_FILE" 2>/dev/null; }

# on | off (the agent has notion = true, but no token or no server yet) | - (not in its roster entry)
notion_state() {
  local line notion
  line="$(roster_line "$1")"
  IFS=$'\t' read -r _ _ _ _ notion _ <<<"$line"
  if [[ "$notion" != "yes" ]]; then
    printf -- '-'
  elif has_notion_token && [[ -f "$NOTION_SERVER" ]]; then
    printf 'on'
  else
    printf 'off'
  fi
}

# MCP config that starts Notion's MCP server through notion-mcp/run.sh, which reads the token.
write_notion_mcp_config() {
  (umask 077 && python3 -c '
import json, sys
server = {"command": "bash", "args": [sys.argv[1]], "env": {"PMJ_CONFIG_DIR": sys.argv[2]}}
json.dump({"mcpServers": {"notion": server}}, sys.stdout, indent=2)
' "$NOTION_DIR/run.sh" "$CONFIG_DIR" >"$1")
}

ensure_worktree() {
  local name="$1" wt="$AGENTS_DIR/$1"
  if [[ ! -e "$wt" ]]; then
    mkdir -p "$AGENTS_DIR"
    git -C "$REPO" worktree add --quiet --detach "$wt" "$REF"
    say "$name: created worktree $wt at $REF"
    return
  fi
  local branch
  branch="$(git -C "$wt" symbolic-ref --quiet --short HEAD 2>/dev/null || true)"
  if [[ -n "$(git -C "$wt" status --porcelain)" ]]; then
    say "$name: worktree has local changes, left at $(git -C "$wt" rev-parse --short HEAD)"
  elif [[ -n "$branch" ]] && git -C "$wt" rev-parse --quiet --verify "refs/remotes/origin/$branch" >/dev/null; then
    # A workflow agent's own branch (such as Sofia's agent/plan-<slug>) stays until it is
    # deleted on GitHub, for example after its PR is merged.
    say "$name: worktree stays on its branch $branch"
  else
    git -C "$wt" checkout --quiet --detach "$REF"
  fi
}

cmd_setup() {
  local user_id=""
  while (($#)); do
    case "$1" in
      --telegram-user-id) user_id="${2:-}"; shift 2 ;;
      *) die "setup: unknown argument '$1'" ;;
    esac
  done

  need git tmux python3 uv bun claude
  [[ -d "$REPO/.git" ]] || die "no git clone at $REPO (set PMJ_REPO)"
  python3 "$ROSTER_PY" list "$ROSTER" >/dev/null || die "roster is invalid"

  mkdir -p "$CONFIG_DIR" "$TG_DIR" "$RUN_DIR"
  chmod 700 "$CONFIG_DIR" "$TG_DIR" "$RUN_DIR"

  if [[ -z "$user_id" && ! -s "$USER_ID_FILE" ]]; then
    read -rp "Your numeric Telegram user id (ask @userinfobot): " user_id
  fi
  if [[ -n "$user_id" ]]; then
    [[ "$user_id" =~ ^[0-9]{1,20}$ ]] || die "the Telegram user id must be digits only"
    (umask 077 && printf '%s\n' "$user_id" >"$USER_ID_FILE")
    say "Stored your Telegram user id."
  fi

  (cd "$NOTION_DIR" && bun install --frozen-lockfile --silent) \
    || die "could not install Notion's MCP server in $NOTION_DIR"
  say "Notion MCP server installed."

  if claude plugin list 2>/dev/null | grep -q "$PLUGIN"; then
    say "Telegram plugin already installed."
  else
    claude plugin install "$PLUGIN"
  fi

  # Every agent worktree shares this clone's config, so the hook runs in all of them.
  git -C "$REPO" config core.hooksPath "$HOOKS_DIR"

  git -C "$REPO" fetch --prune --quiet origin
  local name
  resolve_targets
  for name in "${TARGETS[@]}"; do
    ensure_worktree "$name"
  done

  say "Setup done. Next: launch.sh set-token <name> for each agent, then launch.sh start."
}

cmd_set_token() {
  (($# == 1)) || die "usage: launch.sh set-token <name>"
  local name="$1" token dir user_id
  roster_line "$name" >/dev/null || die "no agent named '$name' in $ROSTER"
  user_id="$(telegram_user_id)"

  read -rsp "Bot token for $name (from @BotFather, input hidden): " token
  printf '\n'
  [[ "$token" =~ ^[0-9]+:[A-Za-z0-9_-]+$ ]] || die "that does not look like a bot token"

  dir="$TG_DIR/$name"
  mkdir -p "$dir"
  chmod 700 "$dir"
  (umask 077 && printf 'TELEGRAM_BOT_TOKEN=%s\n' "$token" >"$dir/.env")
  # Only the human's Telegram account can reach this bot. No pairing step.
  (umask 077 && printf '{\n  "dmPolicy": "allowlist",\n  "allowFrom": ["%s"],\n  "groups": {},\n  "pending": {}\n}\n' \
    "$user_id" >"$dir/access.json")
  say "$name: token stored in $dir (mode 600). Open the bot in Telegram and press Start once."
}

start_one() {
  local name="$1" skill github line wt dir rules settings slot script state mcp
  local -a extra_args=() claude_cmd=()
  line="$(roster_line "$name")"
  IFS=$'\t' read -r name _ skill _ _ github <<<"$line"

  state="$(window_state "$name")"
  if [[ "$state" == "running" ]]; then
    say "$name: already running"
    return
  fi
  [[ "$state" == "dead" ]] && tmux kill-window -t "$(window_target "$name")"

  dir="$TG_DIR/$name"
  if [[ ! -s "$dir/.env" ]]; then
    say "$name: skipped, no bot token (run: launch.sh set-token $name)"
    return
  fi

  ensure_worktree "$name"
  wt="$AGENTS_DIR/$name"
  if [[ ! -f "$wt/.claude/skills/$skill/SKILL.md" ]]; then
    say "$name: skipped, skill '$skill' is not installed at $REF"
    return
  fi

  slot="$SLOTS_DIR/$name"
  rules="$RUN_DIR/$name.rules.md"
  python3 "$ROSTER_PY" render "$ROSTER" "$name" "$RULES_TEMPLATE" \
    --chat-id "$(telegram_user_id)" --project-root "$wt" --slot-dir "$slot" >"$rules"
  settings="$RUN_DIR/$name.settings.json"
  (umask 077 && python3 "$ROSTER_PY" settings "$ROSTER" "$name" --claude-dir "$CLAUDE_DIR" \
    --project-root "$wt" --slot-dir "$slot" >"$settings")

  if [[ "$github" == "yes" ]]; then
    # The dispatcher creates this agent's ticket worktrees here.
    mkdir -p "$slot"
    chmod 700 "$slot"
    extra_args+=(--add-dir "$slot")
  fi

  case "$(notion_state "$name")" in
    on)
      mcp="$RUN_DIR/$name.mcp.json"
      write_notion_mcp_config "$mcp"
      extra_args+=(--mcp-config "$mcp")
      ;;
    off) say "$name: starting without Notion tools (needs NOTION_TOKEN in $ENV_FILE and launch.sh setup)" ;;
  esac

  # Default mode: anything outside the allow list asks the human (relayed to Telegram),
  # whatever default the account or user settings set. --add-dir and --mcp-config take
  # several values, so a flag must follow them.
  claude_cmd=(claude --name "pmj-$name" --permission-mode default --channels "$CHANNEL"
    --settings "$settings" "${extra_args[@]}" --append-system-prompt-file "$rules" "$START_PROMPT")
  script="$RUN_DIR/$name.sh"
  {
    printf '#!/usr/bin/env bash\n'
    printf 'cd %q || exit 1\n' "$wt"
    printf 'export TELEGRAM_STATE_DIR=%q\n' "$dir"
    printf 'exec'
    printf ' %q' "${claude_cmd[@]}"
    printf '\n'
  } >"$script"
  chmod 700 "$script"

  tmux new-window -d -t "$SESSION:" -n "$name" "bash $(printf '%q' "$script")"
  tmux set-option -w -t "$(window_target "$name")" remain-on-exit on
  say "$name: started"
}

cmd_start() {
  local hold=0 names=()
  while (($#)); do
    case "$1" in
      --hold) hold=1; shift ;;
      *) names+=("$1"); shift ;;
    esac
  done

  need git tmux python3 claude
  telegram_user_id >/dev/null
  git -C "$REPO" fetch --prune --quiet origin || say "git fetch failed; using the local copy of $REF"
  tmux has-session -t "=$SESSION" 2>/dev/null \
    || tmux new-session -d -s "$SESSION" -n control -c "$HOME"

  local name
  resolve_targets "${names[@]}"
  for name in "${TARGETS[@]}"; do
    start_one "$name"
  done

  if ((hold)); then
    # Keeps the wsl.exe process that started us alive, so WSL doesn't shut the distro down.
    exec sleep infinity
  fi
}

cmd_stop() {
  need tmux
  if (($# == 0)); then
    if tmux kill-session -t "=$SESSION" 2>/dev/null; then
      say "stopped all agents"
    else
      say "nothing running"
    fi
    return
  fi
  local name
  resolve_targets "$@"
  for name in "${TARGETS[@]}"; do
    if [[ "$(window_state "$name")" == "none" ]]; then
      say "$name: not running"
    else
      tmux kill-window -t "$(window_target "$name")"
      say "$name: stopped"
    fi
  done
}

# Stops the named agents (all by default), then starts them. Passes --hold to start only.
cmd_restart() {
  local arg names=()
  for arg in "$@"; do
    [[ "$arg" == "--hold" ]] || names+=("$arg")
  done
  cmd_stop "${names[@]}"
  cmd_start "$@"
}

cmd_status() {
  need tmux python3
  local name token
  resolve_targets
  printf '%-10s %-8s %-5s %-6s %s\n' AGENT WINDOW BOT TOKEN NOTION
  for name in "${TARGETS[@]}"; do
    token="no"
    [[ -s "$TG_DIR/$name/.env" ]] && token="yes"
    printf '%-10s %-8s %-5s %-6s %s\n' "$name" "$(window_state "$name")" "$(bot_state "$name")" "$token" \
      "$(notion_state "$name")"
  done
}

main() {
  (($#)) || { sed -n '2,13p' "$0"; exit 1; }
  local cmd="$1"
  shift
  case "$cmd" in
    setup) cmd_setup "$@" ;;
    set-token) cmd_set_token "$@" ;;
    start) cmd_start "$@" ;;
    stop) cmd_stop "$@" ;;
    restart) cmd_restart "$@" ;;
    status) cmd_status ;;
    attach) need tmux; exec tmux attach -t "=$SESSION" ;;
    *) die "unknown command '$cmd'" ;;
  esac
}

main "$@"
