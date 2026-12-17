#!/usr/bin/env bash
# Claude Code hook for the agent team: records whether the agent's session is busy or idle, so
# the dispatcher knows when it may type /clear into the session or stop it (dispatcher/README.md).
#
#   activity.sh start   SessionStart: "started" at startup, "cleared" after /clear
#   activity.sh busy    UserPromptSubmit and PreToolUse: a turn is running
#   activity.sh idle    Stop, StopFailure or Interrupt: the turn ended
#
# Writes one line, "<state> <unix milliseconds>", to $PMJ_STATE_DIR/activity/<agent>. Prints nothing,
# because Claude Code adds a SessionStart or UserPromptSubmit hook's output to the conversation,
# and always exits 0, so it never blocks the session.
set -u

name="${PMJ_AGENT_NAME:-}"
[[ "$name" =~ ^[a-z0-9][a-z0-9-]{0,31}$ ]] || exit 0
input="$(cat 2>/dev/null || true)"

case "${1:-}" in
  busy | idle) state="$1" ;;
  start)
    # The hook's input names why the session started: startup, resume, clear or compact.
    if [[ "$input" =~ \"source\"[[:space:]]*:[[:space:]]*\"([a-z]+)\" ]]; then
      case "${BASH_REMATCH[1]}" in
        clear) state=cleared ;;
        startup) state=started ;;
        *) exit 0 ;;
      esac
    else
      exit 0
    fi
    ;;
  *) exit 0 ;;
esac

dir="${PMJ_STATE_DIR:-$HOME/.local/state/pmj-agents}/activity"
mkdir -p "$dir" 2>/dev/null && chmod 700 "$dir" 2>/dev/null
file="$dir/$name"
printf '%s %s\n' "$state" "$(date +%s%3N)" >"$file.$$" 2>/dev/null && mv -f "$file.$$" "$file" 2>/dev/null
exit 0
