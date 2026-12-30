#!/usr/bin/env bash
# Pick Ma Job agent team launcher. Runs in WSL as the agent user (see README.md).
#
#   launch.sh setup [--telegram-user-id ID]   check tools, store the human's Telegram id,
#                                             install the Telegram and Figma plugins, Notion's
#                                             MCP server and the pmj-events channel, create
#                                             worktrees
#   launch.sh set-token <name>                store an agent's bot token (input hidden)
#   launch.sh set-github-app <client-id> <key.pem>  store the agents' GitHub App and its private key
#   launch.sh start [--hold] [--all] [name...] start the dispatcher, which starts agents when they
#                                             are needed; or the named agents; --all: every agent
#   launch.sh stop [name...]                  stop them (all by default)
#   launch.sh restart [--hold] [--all] [name...]  stop, then start
#   launch.sh clear <name>                    type /clear into a running agent's session
#   launch.sh state [name]                    print an agent's window state: running, dead or none;
#                                             without a name, "<window> <state>" for each window
#   launch.sh status                          one line per agent, and the dispatcher
#   launch.sh attach                          open the tmux session
#
# "dispatcher" can be named like an agent, for example: launch.sh restart dispatcher.
# Paths can be changed with PMJ_REPO, PMJ_AGENTS_DIR, PMJ_SLOTS_DIR, PMJ_CONFIG_DIR,
# PMJ_STATE_DIR, PMJ_ROSTER, PMJ_TMUX_SESSION and PMJ_AGENTS_REF (the commit agents'
# worktrees check out).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="${PMJ_REPO:-$HOME/pmj/repo}"
AGENTS_DIR="${PMJ_AGENTS_DIR:-$HOME/pmj/agents}"
SLOTS_DIR="${PMJ_SLOTS_DIR:-$HOME/pmj/slots}"
CONFIG_DIR="${PMJ_CONFIG_DIR:-$HOME/.config/pmj-agents}"
STATE_DIR="${PMJ_STATE_DIR:-$HOME/.local/state/pmj-agents}"
ROSTER="${PMJ_ROSTER:-$SCRIPT_DIR/agents.toml}"
SESSION="${PMJ_TMUX_SESSION:-pmj-agents}"
REF="${PMJ_AGENTS_REF:-origin/master}"

PLUGIN="telegram@claude-plugins-official"
CHANNEL="plugin:$PLUGIN"
# Figma's own plugin: its remote MCP server and skills. On only for agents with figma = true.
FIGMA_PLUGIN="figma@claude-plugins-official"
TG_DIR="$CONFIG_DIR/telegram"
RUN_DIR="$CONFIG_DIR/run"
USER_ID_FILE="$CONFIG_DIR/telegram-user-id"
ROSTER_PY="$SCRIPT_DIR/lib/roster.py"
RULES_TEMPLATE="$SCRIPT_DIR/prompts/team-rules.md"
CLAUDE_DIR="$SCRIPT_DIR/claude"
HOOKS_DIR="$SCRIPT_DIR/hooks"
# Claude Code hooks of the agents' sessions (not git hooks).
CLAUDE_HOOKS_DIR="$CLAUDE_DIR/hooks"
ENV_FILE="$CONFIG_DIR/.env"
NOTION_DIR="$SCRIPT_DIR/notion-mcp"
NOTION_SERVER="$NOTION_DIR/node_modules/@notionhq/notion-mcp-server/bin/cli.mjs"
CHANNEL_DIR="$SCRIPT_DIR/channel"
CHANNEL_SDK="$CHANNEL_DIR/node_modules/@modelcontextprotocol/sdk/package.json"
SECRET_FILE="$CONFIG_DIR/events-secret"
DEV_CHANNEL="server:pmj-events"
DEV_PROMPT="I am using this for local development"
# Claude Code asks this before it adds an --add-dir folder it doesn't trust yet.
ADD_DIR_PROMPT="Adding a new directory"
DISPATCHER="dispatcher"
DISPATCHER_DIR="$SCRIPT_DIR/dispatcher"
GITHUB_DIR="$SCRIPT_DIR/github"
# app.json, key.pem and token.json of the agents' GitHub App (github/app.ts).
GITHUB_APP_DIR="$CONFIG_DIR/github-app"
# Written by claude/hooks/activity.sh: "<busy|idle|started|cleared> <unix milliseconds>" per agent.
ACTIVITY_DIR="$STATE_DIR/activity"
# The agents' settings turn idle compaction off (2.1.290), their hooks use Interrupt (2.1.335), and
# auto mode's safety check needs 2.1.345 from 16 February 2027.
MIN_CLAUDE_VERSION="2.1.345"

die() { printf 'launch.sh: %s\n' "$*" >&2; exit 1; }
say() { printf '%s\n' "$*"; }

need() {
  local cmd
  for cmd in "$@"; do
    command -v "$cmd" >/dev/null 2>&1 || die "'$cmd' is not installed or not on PATH"
  done
}

# Roster lines: name<TAB>display<TAB>skill<TAB>role<TAB>notion<TAB>github (yes|no)<TAB>port (or -)
# <TAB>model (or -)<TAB>figma (yes|no)<TAB>permission mode (default|auto)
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
    if [[ "$name" != "$DISPATCHER" ]]; then
      roster_line "$name" >/dev/null || die "no agent named '$name' in $ROSTER"
    fi
    TARGETS+=("$name")
  done
}

# Warns when Claude Code is older than the agents' settings need.
check_claude_version() {
  local version
  version="$(claude --version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -n 1 || true)"
  if [[ -z "$version" ]] \
      || [[ "$(printf '%s\n%s\n' "$MIN_CLAUDE_VERSION" "$version" | sort -V | head -n 1)" != "$MIN_CLAUDE_VERSION" ]]; then
    say "Claude Code ${version:-of unknown version} is older than $MIN_CLAUDE_VERSION, which the agents' settings need; run: claude update"
  fi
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

has_secret() { grep -q "^$1=." "$ENV_FILE" 2>/dev/null; }
has_notion_token() { has_secret NOTION_TOKEN; }
has_github_app() { [[ -s "$GITHUB_APP_DIR/app.json" && -s "$GITHUB_APP_DIR/key.pem" ]]; }

# The pmj-events channel can start: its dependencies are installed and the secret exists.
channel_ready() { [[ -f "$CHANNEL_SDK" && -s "$SECRET_FILE" ]]; }

dispatcher_port() { python3 "$ROSTER_PY" dispatcher "$ROSTER"; }

# true when something answers GET /health on 127.0.0.1:<port>
http_up() {
  command -v curl >/dev/null 2>&1 \
    && curl -fsS --max-time 1 -o /dev/null "http://127.0.0.1:$1/health" 2>/dev/null
}

# on | off (the agent has notion = true, but no token or no server yet) | - (not in its roster entry)
notion_state() {
  local line notion
  line="$(roster_line "$1")"
  IFS=$'\t' read -r _ _ _ _ notion _ _ _ <<<"$line"
  if [[ "$notion" != "yes" ]]; then
    printf -- '-'
  elif has_notion_token && [[ -f "$NOTION_SERVER" ]]; then
    printf 'on'
  else
    printf 'off'
  fi
}

# on | off (the agent has figma = true, but the Figma plugin isn't installed) | - (not in its
# roster entry). The second argument, when given, is the output of `claude plugin list`.
figma_state() {
  local line figma plugins
  line="$(roster_line "$1")"
  IFS=$'\t' read -r _ _ _ _ _ _ _ _ figma _ <<<"$line"
  if [[ "$figma" != "yes" ]]; then
    printf -- '-'
    return
  fi
  if (($# > 1)); then plugins="$2"; else plugins="$(claude plugin list 2>/dev/null || true)"; fi
  if grep -qF "$FIGMA_PLUGIN" <<<"$plugins"; then printf 'on'; else printf 'off'; fi
}

# MCP config for an agent: Notion's MCP server (through notion-mcp/run.sh, which reads the
# token) and the pmj-events channel, each when wanted. No secret goes into the file.
# Arguments: file, notion (yes|no), channel (yes|no), agent name, agent port, dispatcher port.
write_mcp_config() {
  (umask 077 && python3 -c '
import json, sys
out, notion, channel, name, port, dispatcher_port, run_sh, config, bun, server, secret = sys.argv[1:]
servers = {}
if notion == "yes":
    servers["notion"] = {"command": "bash", "args": [run_sh], "env": {"PMJ_CONFIG_DIR": config}}
if channel == "yes":
    servers["pmj-events"] = {
        "command": bun,
        "args": [server],
        "env": {
            "PMJ_AGENT_NAME": name,
            "PMJ_EVENTS_PORT": port,
            "PMJ_EVENTS_SECRET_FILE": secret,
            "PMJ_DISPATCHER_URL": f"http://127.0.0.1:{dispatcher_port}/agent-message",
        },
    }
with open(out, "w", encoding="utf-8") as f:
    json.dump({"mcpServers": servers}, f, indent=2)
' "$@" "$NOTION_DIR/run.sh" "$CONFIG_DIR" "$(command -v bun)" "$CHANNEL_DIR/src/server.ts" "$SECRET_FILE")
}

# Claude Code asks once per start before it loads a development channel. Answer that warning
# only when the screen shows it naming no channel but pmj-events; otherwise leave it to the
# human (launch.sh attach). Runs in the background, one per agent.
confirm_dev_channel() {
  local name="$1" target screen i
  target="$(window_target "$name")"
  for ((i = 0; i < 120; i++)); do
    screen="$(tmux capture-pane -p -t "$target" 2>/dev/null)" || return 0
    grep -qF "$DEV_PROMPT" <<<"$screen" && break
    if grep -qF "$ADD_DIR_PROMPT" <<<"$screen"; then
      say "$name: Claude Code asks whether to trust $SLOTS_DIR/$name. Trust $SLOTS_DIR once (README, setup step 7), then: launch.sh restart $name"
      return 0
    fi
    sleep 0.25
  done
  if ((i == 120)); then
    say "$name: no development channels prompt seen in 30 s; check its window if events don't arrive"
    return 0
  fi
  if ! grep -qF 'pmj-events' <<<"$screen" \
      || grep -oE '(server|plugin):[A-Za-z0-9@._-]+' <<<"$screen" | grep -vxF "$DEV_CHANNEL" >/dev/null; then
    say "$name: the development channels prompt names other channels; answer it yourself (launch.sh attach)"
    return 0
  fi
  for ((i = 0; i < 6; i++)); do
    if grep -qF "❯" <<<"$(grep -F "$DEV_PROMPT" <<<"$screen")"; then
      tmux send-keys -t "$target" Enter
      sleep 1
      if ! tmux capture-pane -p -t "$target" 2>/dev/null | grep -qF "$DEV_PROMPT"; then
        say "$name: confirmed the development channels prompt for pmj-events"
        return 0
      fi
      break
    fi
    tmux send-keys -t "$target" Down
    sleep 0.3
    screen="$(tmux capture-pane -p -t "$target" 2>/dev/null)" || return 0
  done
  say "$name: could not answer the development channels prompt; answer it yourself (launch.sh attach)"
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

  need git tmux python3 uv bun claude gh
  [[ -d "$REPO/.git" ]] || die "no git clone at $REPO (set PMJ_REPO)"
  python3 "$ROSTER_PY" list "$ROSTER" >/dev/null || die "roster is invalid"

  mkdir -p "$CONFIG_DIR" "$TG_DIR" "$RUN_DIR" "$SLOTS_DIR"
  chmod 700 "$CONFIG_DIR" "$TG_DIR" "$RUN_DIR" "$SLOTS_DIR"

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
  (cd "$CHANNEL_DIR" && bun install --frozen-lockfile --production --silent) \
    || die "could not install the pmj-events channel in $CHANNEL_DIR"
  say "pmj-events channel installed."

  # The secret the dispatcher and the agents' channels share. Never shown, never in the repo.
  if [[ ! -s "$SECRET_FILE" ]]; then
    (umask 077 && python3 -c 'import secrets; print(secrets.token_hex(32))' >"$SECRET_FILE")
    say "Created the events secret $SECRET_FILE."
  fi
  chmod 600 "$SECRET_FILE"

  # Only agent sessions load the plugins: each agent's --settings enables the ones it gets.
  # A plain `claude` run as this user would start the Telegram plugin without a bot token, and
  # after that failure Claude Code skips the plugin in every session of this user for 15 minutes.
  # The Figma plugin is on only for agents with figma = true (claude/figma.json).
  local plugin label disabled
  for plugin in "$PLUGIN" "$FIGMA_PLUGIN"; do
    label="Telegram"
    [[ "$plugin" == "$FIGMA_PLUGIN" ]] && label="Figma"
    if claude plugin list 2>/dev/null | grep -qF "$plugin"; then
      say "$label plugin already installed."
    else
      claude plugin install "$plugin"
    fi
    if disabled="$(claude plugin disable "$plugin" --scope user --json 2>/dev/null)"; then
      say "$label plugin turned off outside agent sessions."
    elif ! grep -qF '"alreadyInGoalState":true' <<<"$disabled"; then
      die "could not turn off $plugin in user settings: ${disabled:-no output} (needs Claude Code 2.1.268 or later)"
    fi
  done

  # Every agent worktree shares this clone's config, so the hook and the credential helper
  # apply in all of them. The empty helper first clears helpers from other git config files.
  git -C "$REPO" config core.hooksPath "$HOOKS_DIR"
  git -C "$REPO" config --replace-all credential.https://github.com.helper ""
  git -C "$REPO" config --add credential.https://github.com.helper "!bash '$GITHUB_DIR/git-credential.sh'"

  git -C "$REPO" fetch --prune --quiet origin
  local name
  resolve_targets
  for name in "${TARGETS[@]}"; do
    ensure_worktree "$name"
  done

  has_github_app || say "No GitHub App yet: run launch.sh set-github-app before workflow agents push."
  say "Setup done. Next: launch.sh set-token <name> for each agent, then launch.sh start."
}

# Checks the agents' GitHub App with GitHub and stores it with its private key, for the
# dispatcher, the agents' gh (github/bin/gh) and git (github/git-credential.sh), and makes it
# the commit author of the agents' clone.
cmd_set_github_app() {
  (($# == 2)) || die "usage: launch.sh set-github-app <client-id> <private-key.pem>"
  need git bun
  local app="$1" key="$2" url repo out login id permissions
  [[ "$app" =~ ^[A-Za-z0-9.]+$ ]] || die "'$app' does not look like a GitHub App's client ID"
  [[ -f "$key" && -r "$key" ]] || die "cannot read the private key $key"
  key="$(cd "$(dirname "$key")" && pwd)/$(basename "$key")"
  url="$(git -C "$REPO" remote get-url origin)"
  [[ "$url" =~ ^https://github\.com/([A-Za-z0-9._-]+/[A-Za-z0-9._-]+)$ ]] \
    || die "origin is $url. Agents push over HTTPS with the App's token: set an https://github.com/ remote."
  repo="${BASH_REMATCH[1]%.git}"

  mkdir -p "$CONFIG_DIR"
  chmod 700 "$CONFIG_DIR"
  out="$(cd "$GITHUB_DIR" && bun app.ts register --dir "$GITHUB_APP_DIR" --app "$app" --key "$key" \
    --repo "$repo")" || die "the GitHub App was not stored"
  read -r login id permissions <<<"$out"
  [[ "$login" =~ ^[A-Za-z0-9-]+\[bot\]$ && "$id" =~ ^[0-9]+$ ]] || die "unexpected answer from github/app.ts: $out"

  git -C "$REPO" config user.name "$login"
  git -C "$REPO" config user.email "$id+$login@users.noreply.github.com"
  say "Stored the GitHub App $login in $GITHUB_APP_DIR (mode 700). Agents commit, push and open PRs as $login."
  say "Its permissions: $permissions"
  if has_secret GH_TOKEN; then
    sed -i '/^GH_TOKEN=/d' "$ENV_FILE"
    say "Removed the old GH_TOKEN from $ENV_FILE. Revoke it on GitHub too."
  fi
  say "Delete $key: the agents use their own copy."
  say "Restart the dispatcher and the workflow agents to use it: launch.sh restart dispatcher sofia amelia-1 amelia-2 amelia-3"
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

# shellcheck disable=SC2016 # it writes "$VAR" into the start script as it is
start_one() {
  local name="$1" skill github port model figma mode line wt dir rules settings slot script state notion channel=no
  local -a extra_args=() claude_cmd=()
  line="$(roster_line "$name")"
  IFS=$'\t' read -r name _ skill _ _ github port model figma mode <<<"$line"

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
    --project-root "$wt" --slot-dir "$slot" --repo-dir "$REPO" --hooks-dir "$CLAUDE_HOOKS_DIR" >"$settings")

  if [[ "$github" == "yes" ]]; then
    # The dispatcher creates this agent's ticket worktrees here.
    mkdir -p "$slot"
    chmod 700 "$slot"
    extra_args+=(--add-dir "$slot")
  fi

  notion="$(notion_state "$name")"
  [[ "$notion" == "off" ]] && say "$name: starting without Notion tools (needs NOTION_TOKEN in $ENV_FILE and launch.sh setup)"
  if [[ "$figma" == "yes" && "$(figma_state "$name")" == "off" ]]; then
    say "$name: starting without Figma tools (run launch.sh setup)"
  fi
  if [[ "$port" != "-" ]]; then
    if channel_ready; then
      channel=yes
    else
      say "$name: starting without pmj-events (run launch.sh setup)"
    fi
  fi
  if [[ "$notion" == "on" || "$channel" == "yes" ]]; then
    local mcp="$RUN_DIR/$name.mcp.json"
    write_mcp_config "$mcp" "$([[ "$notion" == "on" ]] && echo yes || echo no)" "$channel" \
      "$name" "$port" "$(dispatcher_port)"
    extra_args+=(--mcp-config "$mcp")
  fi

  # The roster's permission mode, whatever default the account or user settings set. In default
  # mode, anything outside the allow list asks the human (relayed to Telegram). In auto mode,
  # Claude Code's safety check decides instead, except on the steps that always ask.
  # --channels, the development channels flag, --add-dir and --mcp-config take several values,
  # so a flag must follow each.
  # No first prompt: the session costs nothing until a message or an event arrives.
  claude_cmd=(claude --name "pmj-$name" --permission-mode "$mode" --channels "$CHANNEL")
  [[ "$model" != "-" ]] && claude_cmd+=(--model "$model")
  [[ "$channel" == "yes" ]] && claude_cmd+=(--dangerously-load-development-channels "$DEV_CHANNEL")
  claude_cmd+=(--settings "$settings" "${extra_args[@]}" --append-system-prompt-file "$rules")
  script="$RUN_DIR/$name.sh"
  {
    printf '#!/usr/bin/env bash\n'
    printf 'cd %q || exit 1\n' "$wt"
    printf 'export TELEGRAM_STATE_DIR=%q\n' "$dir"
    # For claude/hooks/activity.sh.
    printf 'export PMJ_AGENT_NAME=%q PMJ_STATE_DIR=%q\n' "$name" "$STATE_DIR"
    if [[ "$github" == "yes" ]]; then
      # gh gets the GitHub App's token through github/bin/gh, never in this environment.
      printf 'export PMJ_CONFIG_DIR=%q\n' "$CONFIG_DIR"
      printf 'PMJ_GH="$(command -v gh || true)"\nexport PMJ_GH\n'
      printf 'export PATH=%q:"$PATH"\n' "$GITHUB_DIR/bin"
    fi
    printf 'exec'
    printf ' %q' "${claude_cmd[@]}"
    printf '\n'
  } >"$script"
  chmod 700 "$script"

  # The dispatcher doesn't stop an agent it sees as idle for a while, so a fresh start counts as
  # activity until the session's own SessionStart hook writes its state.
  mkdir -p "$ACTIVITY_DIR"
  chmod 700 "$STATE_DIR" "$ACTIVITY_DIR"
  printf 'started %s\n' "$(date +%s%3N)" >"$ACTIVITY_DIR/$name"

  tmux new-window -d -t "$SESSION:" -n "$name" "bash $(printf '%q' "$script")"
  tmux set-option -w -t "$(window_target "$name")" remain-on-exit on
  say "$name: started"
  if [[ "$channel" == "yes" ]]; then
    confirm_dev_channel "$name" &
  fi
}

# The dispatcher runs in its own window and restarts 15 s after any exit.
# shellcheck disable=SC2016 # it writes "$VAR" into the start script as it is
start_dispatcher() {
  local state script log="$STATE_DIR/dispatcher.log"
  state="$(window_state "$DISPATCHER")"
  if [[ "$state" == "running" ]]; then
    say "$DISPATCHER: already running"
    return
  fi
  [[ "$state" == "dead" ]] && tmux kill-window -t "$(window_target "$DISPATCHER")"
  if ! has_secret NOTION_TOKEN || ! has_github_app || [[ ! -s "$SECRET_FILE" ]]; then
    say "$DISPATCHER: skipped, needs NOTION_TOKEN in $ENV_FILE, launch.sh set-github-app and launch.sh setup"
    return
  fi
  mkdir -p "$STATE_DIR"
  chmod 700 "$STATE_DIR"
  script="$RUN_DIR/$DISPATCHER.sh"
  {
    printf '#!/usr/bin/env bash\n'
    printf 'cd %q || exit 1\n' "$DISPATCHER_DIR"
    printf 'export PMJ_REPO=%q PMJ_SLOTS_DIR=%q PMJ_CONFIG_DIR=%q PMJ_STATE_DIR=%q PMJ_ROSTER=%q\n' \
      "$REPO" "$SLOTS_DIR" "$CONFIG_DIR" "$STATE_DIR" "$ROSTER"
    # The dispatcher starts, clears and stops agents through this launcher, with the same paths.
    printf 'export PMJ_LAUNCH=%q PMJ_AGENTS_DIR=%q PMJ_TMUX_SESSION=%q PMJ_AGENTS_REF=%q\n' \
      "$SCRIPT_DIR/launch.sh" "$AGENTS_DIR" "$SESSION" "$REF"
    printf 'log=%q\n' "$log"
    printf 'while true; do\n'
    printf '  bun src/main.ts 2> >(tee -a "$log" >&2)\n'
    printf '  code=$?\n'
    printf '  printf "%%s pmj-dispatcher exited with %%s; restarting in 15 s\\n" "$(date -Is)" "$code" | tee -a "$log" >&2\n'
    printf '  sleep 15\n'
    printf 'done\n'
  } >"$script"
  chmod 700 "$script"
  tmux new-window -d -t "$SESSION:" -n "$DISPATCHER" "bash $(printf '%q' "$script")"
  say "$DISPATCHER: started (log: $log)"
}

# Without names, only the dispatcher starts: it starts each agent when a message or an event
# needs it, and stops agents that have been idle for a while. --all also starts every agent.
cmd_start() {
  local hold=0 all=0 names=()
  while (($#)); do
    case "$1" in
      --hold) hold=1; shift ;;
      --all) all=1; shift ;;
      *) names+=("$1"); shift ;;
    esac
  done

  need git tmux python3 claude
  telegram_user_id >/dev/null
  check_claude_version
  git -C "$REPO" fetch --prune --quiet origin || say "git fetch failed; using the local copy of $REF"
  tmux has-session -t "=$SESSION" 2>/dev/null \
    || tmux new-session -d -s "$SESSION" -n control -c "$HOME"

  local name
  TARGETS=()
  if ((${#names[@]})); then
    resolve_targets "${names[@]}"
  else
    start_dispatcher
    ((all)) && resolve_targets
  fi
  for name in "${TARGETS[@]}"; do
    if [[ "$name" == "$DISPATCHER" ]]; then
      start_dispatcher
    else
      start_one "$name"
    fi
  done
  # Wait for the development channels prompts to be answered.
  wait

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

# Stops the named agents (all by default), then starts them. Passes --hold and --all to start only.
cmd_restart() {
  local arg names=()
  for arg in "$@"; do
    [[ "$arg" == "--hold" || "$arg" == "--all" ]] || names+=("$arg")
  done
  cmd_stop "${names[@]}"
  cmd_start "$@"
}

# Types /clear into a running agent's session. The dispatcher calls this only while the session
# is idle (claude/hooks/activity.sh); typed during a turn, Claude Code would queue it until the turn ends.
cmd_clear() {
  (($# == 1)) || die "usage: launch.sh clear <name>"
  local name="$1" target
  need tmux python3
  roster_line "$name" >/dev/null || die "no agent named '$name' in $ROSTER"
  if [[ "$(window_state "$name")" != "running" ]]; then
    say "$name: not running, nothing to clear"
    return
  fi
  target="$(window_target "$name")"
  tmux send-keys -t "$target" -l '/clear'
  sleep 0.5
  tmux send-keys -t "$target" Enter
  say "$name: typed /clear"
}

cmd_state() {
  need tmux
  if (($# == 0)); then
    tmux list-panes -s -t "=$SESSION" -F '#{window_name} #{?pane_dead,dead,running}' 2>/dev/null || true
    return
  fi
  (($# == 1)) || die "usage: launch.sh state [name]"
  [[ "$1" =~ ^[a-z0-9][a-z0-9-]{0,31}$ ]] || die "invalid name '$1'"
  window_state "$1"
  printf '\n'
}

# "busy 3m", "idle 42m" (since the last turn ended), "started 1m", "cleared 5m", or "-".
activity_state() {
  local file="$ACTIVITY_DIR/$1" state at
  [[ -s "$file" ]] || { printf -- '-'; return; }
  read -r state at <"$file" || true
  if [[ "$state" =~ ^(busy|idle|started|cleared)$ && "$at" =~ ^[0-9]+$ ]]; then
    printf '%s %sm' "$state" "$((($(date +%s%3N) - at) / 60000))"
  else
    printf -- '-'
  fi
}

cmd_status() {
  need tmux python3
  local name token port model events line plugins=""
  resolve_targets
  command -v claude >/dev/null 2>&1 && plugins="$(claude plugin list 2>/dev/null || true)"
  printf '%-10s %-8s %-5s %-6s %-6s %-6s %-6s %-7s %s\n' AGENT WINDOW BOT TOKEN NOTION FIGMA EVENTS MODEL ACTIVITY
  for name in "${TARGETS[@]}"; do
    token="no"
    [[ -s "$TG_DIR/$name/.env" ]] && token="yes"
    line="$(roster_line "$name")"
    IFS=$'\t' read -r _ _ _ _ _ _ port model _ <<<"$line"
    events="-"
    if [[ "$port" != "-" ]]; then
      events="down"
      http_up "$port" && events="up"
    fi
    printf '%-10s %-8s %-5s %-6s %-6s %-6s %-6s %-7s %s\n' "$name" "$(window_state "$name")" "$(bot_state "$name")" \
      "$token" "$(notion_state "$name")" "$(figma_state "$name" "$plugins")" "$events" "$model" "$(activity_state "$name")"
  done
  events="down"
  http_up "$(dispatcher_port)" && events="up"
  printf '%-10s %-8s %-5s\n' "$DISPATCHER" "$(window_state "$DISPATCHER")" "$events"
}

main() {
  (($#)) || { sed -n '2,23p' "$0"; exit 1; }
  local cmd="$1"
  shift
  case "$cmd" in
    setup) cmd_setup "$@" ;;
    set-token) cmd_set_token "$@" ;;
    set-github-app) cmd_set_github_app "$@" ;;
    start) cmd_start "$@" ;;
    stop) cmd_stop "$@" ;;
    restart) cmd_restart "$@" ;;
    clear) cmd_clear "$@" ;;
    state) cmd_state "$@" ;;
    status) cmd_status ;;
    attach) need tmux; exec tmux attach -t "=$SESSION" ;;
    *) die "unknown command '$cmd'" ;;
  esac
}

main "$@"
