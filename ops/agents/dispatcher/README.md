# pmj-dispatcher

A small Bun program with no LLM. Every 60 seconds it reads the Notion Tickets database and the agents' pull requests, applies the team's rules in plain code, and sends events to the agents' `pmj-events` channels (`../channel/`). Between those polls it looks for merged pull requests every 10 seconds, and reads the board right after each turn of an agent that owns a ticket. It also routes agents' `message_agent` calls to each other, and runs the agents' sessions: it starts an agent when it is needed, clears its context when its human asks or its next ticket starts, and stops it when it has been idle for an hour.

The rules it enforces are in `src/rules.ts`, and the workflow the agents follow is `.claude/skills/pmj-ticket-workflow`.

## What it does

The dispatcher acts only on tickets with Origin = Agent. It compares each status with the one it saw at the last poll, and decides who changed it from the page's `last_edited_by`:

- the "PMJ agents" integration is an agent;
- a Notion person is the human, or only the people in `NOTION_HUMAN_USER_IDS` when that is set;
- anyone else, such as another integration, is neither.

| Change | Action |
|---|---|
| Approved, Changes Requested or Not Approved After PR, set by anyone but the human | Set back to the previous status; alert the lead agent. Nothing starts. |
| The human sets Approved | Queue the ticket. It starts when all of these hold: every Depends on ticket is Done; its Touches don't overlap a running ticket (In Progress, In Review (PR), Not Approved After PR, or handed to a slot, Human tickets included); a developer slot is free and its session answers. Until then, the ticket gets one Notion comment per new blocker. |
| A queued ticket starts | `git fetch origin <release branch>`, then a worktree at `~/pmj/slots/<agent>/pmj-<n>` on a new branch `agent/pmj-<n>-<slug>` from `origin/<release branch>`, then `ticket_approved` to that agent. |
| The human sets Changes Requested | `changes_requested` to the product owner. |
| The human sets Not Approved After PR | `pr_not_approved` to the owning developer. |
| Done | Delete the untracked files in the worktree's `_bmad-output/`, remove the ticket's worktree (the branch stays), free the slot, look at the queue again. Then clear contexts (below). |
| Dropped while a developer owns it | `ticket_dropped` to the developer, then as for Done. |
| The ticket's PR is merged | `pr_merged` to the owner, once. Checked every 10 seconds (`PMJ_WAKE_SECONDS`) once a poll has seen the PR. |
| New comments or reviews on the PR by a person who can write to the repo, not the agents | `pr_comment` to the owner, with the text. |
| The PR targets another branch than the plan's release branch, or is closed without merging | Alert the lead, once. |

Events that can't be delivered, because the agent's session isn't running, wait in order; the dispatcher starts that agent and delivers them once its channel answers. The dispatcher never writes to GitHub, and never deletes a branch.

## Agent sessions

Every 10 seconds (`PMJ_WAKE_SECONDS`) the dispatcher looks after the sessions, through `launch.sh state`, `start <name>`, `clear <name>` and `stop <name>`, and the activity files that `../claude/hooks/activity.sh` writes (`busy`, `idle`, `started` or `cleared`, and when).

| When | What it does |
|---|---|
| A ticket's owner ends a turn | The dispatcher reads the board within a second or two, because the agent may have changed its ticket, for example to Done. If that read fails or comes too early, the next poll catches the change. |
| An event or an agent message waits for an agent that isn't running | `launch.sh start <name>`, one start at a time and at most once every 2 minutes per agent. A failed start alerts the lead once. |
| A ticket is Approved | It goes to a free developer slot whose session answers, or else to a stopped one, which is then started. A slot whose last start failed isn't used. |
| A ticket is Done or Dropped: its developer | `ticket_closed`: it adds unfinished work with `add_backlog` (below) and keeps its context. A second or two after that turn has ended, its bot sends the buttons `Clear context` and `Continue conversation` (D-181); if Telegram refuses them, it tries again every 10 seconds. With no session, or one without a turn since its last clear, it gets neither. |
| A ticket is Done or Dropped: each running agent the developer exchanged `message_agent` messages with while it held the ticket | `prepare_clear`: it adds unfinished work, then its context is cleared. Not for an agent that owns, or talked with the owner of, another ticket that is still running, or that has its own buttons open. |
| An agent calls `clear_context` (its human sent `/clear` or pressed `Clear context`) | A clear. Once the session confirms it, the agent's bot tells the human `Context cleared.` and takes the buttons away; if it doesn't confirm, the bot says so. |
| An agent calls `keep_context` (its human pressed `Continue conversation`) | The bot answers `Context kept.` and leaves only `Clear context`. The developer gets no ticket until its context is cleared or it was idle for 60 minutes. |
| An Approved ticket finds no free developer but one whose human pressed neither button | `prepare_clear`, a clear, then `ticket_approved`. `prepare_clear` is left out when the developer had no turn since it saved its work. |
| A clear waits | Once the agent's turn has ended and it has been idle for a second, the dispatcher types `/clear`; it checks every second. Events queued after the request wait until the session confirms the clear (SessionStart with source `clear`); with no confirmation in a minute, the lead is alerted and the events go out. |
| A developer's context is cleared after a ticket, or its session has stopped | Before the events held for it go out, the dispatcher deletes the untracked files in `_bmad-output/` of the developer's own worktree, `~/pmj/agents/<name>`, where BMAD keeps its build plans (D-155). |
| An agent has had no turn for 60 minutes (`PMJ_IDLE_STOP_MINUTES`) | `launch.sh stop <name>`, unless it owns a ticket, has events waiting, is being cleared, or is busy. A developer whose context is still open after a ticket gets `prepare_clear` first, if it had a turn since it saved its work. |
| The human writes to a stopped agent's bot | The bot answers `Starting <Name>.`, and the dispatcher starts the agent, whose Telegram plugin then receives the message. `/clear` or a button alone is answered and dropped without starting the agent. Messages from anyone else are dropped, as the plugin would. |

**Decisions (D-140).** When `decisions_data_source` is set, every poll also reads the Decisions database. A row set to Decided, Rejected or Superseded by anyone but the human is set back to its previous status (a new row to Proposed), and the lead is alerted. The first poll only records the rows. `propose_decision(decision, kind, context)` POSTs to `/decision`, which adds a row with Status Proposed (kind `decision`) or Open (kind `question`), Source "<Name> (<name>), <date>" and the context as paragraphs, and answers "D-<n> <url>". The dispatcher writes it with its own `NOTION_TOKEN`.

**Backlog.** `add_backlog(title, text, estimated_minutes)` POSTs to the dispatcher's `/backlog`, which creates a page in the Tickets data source with Origin Agent, Status Draft, Estimated time (min), and the text as paragraphs ending "Added as backlog by <Name> (<name>)." The dispatcher writes it with its own `NOTION_TOKEN`, so agents without Notion tools can add backlog too.

**Telegram.** For stopped agents only, the dispatcher calls the Bot API with the agent's token from `~/.config/pmj-agents/telegram/<name>/.env` (mode 600): `getUpdates` without an offset, which shows waiting messages without taking them, and with an offset only to drop a lone `/clear`, a lone button press or strangers' messages ([getUpdates](https://core.telegram.org/bots/api#getupdates): a message stays until a call with a higher offset confirms it, for at most 24 hours). It never polls a running agent's bot, because the plugin is that bot's only poller and a second one gets 409 Conflict. Errors are logged without the URL, which holds the token.

The buttons are a [reply keyboard](https://core.telegram.org/bots/api#replykeyboardmarkup), sent with `sendMessage`, which doesn't clash with the plugin's polling. Pressing one sends its text as an ordinary message, so it reaches the agent through the plugin, and the agent calls `clear_context` or `keep_context`. Inline buttons would send a callback to the plugin instead, which doesn't know them. Because of this, a press costs one agent turn.

## Settings

| Where | What |
|---|---|
| `ops/agents/agents.toml`, `[dispatcher]` | `port` on 127.0.0.1 (8790), `notion_data_source` (the Tickets data source), optional `decisions_data_source` (the Decisions data source), `developers`, `product_owner`, `lead` |
| `ops/agents/agents.toml`, `[plans]` and each agent's `port` | release branch per Plan; each agent's channel port |
| `~/.config/pmj-agents/.env` (mode 600) | `NOTION_TOKEN` (the "PMJ agents" integration); optional `NOTION_HUMAN_USER_IDS` and `GITHUB_HUMAN_LOGINS`, comma-separated |
| `~/.config/pmj-agents/github-app/` (mode 700) | the agents' GitHub App and its current token, stored by `launch.sh set-github-app` |
| `~/.config/pmj-agents/events-secret` (mode 600) | the secret shared with the channels, one line of at least 32 characters |
| `~/.local/state/pmj-agents/state.json` (mode 600) | what the dispatcher remembers: last statuses, the queue, slot assignments, PR feedback already sent, undelivered events, pending clears and contexts open after a ticket. Written atomically. |

| `~/.config/pmj-agents/telegram-user-id` | the human's Telegram id. Without it, the dispatcher doesn't look at stopped agents' bots. |
| `~/.local/state/pmj-agents/activity/<name>` | each session's last state, written by `../claude/hooks/activity.sh` |

Environment overrides: `PMJ_REPO` (default `~/pmj/repo`), `PMJ_SLOTS_DIR`, `PMJ_AGENTS_DIR` (default `~/pmj/agents`), `PMJ_CONFIG_DIR`, `PMJ_EVENTS_SECRET_FILE`, `PMJ_STATE_DIR`, `PMJ_ROSTER`, `PMJ_POLL_SECONDS` (default 60, at least 30), `PMJ_LAUNCH` (default `../launch.sh`), `PMJ_WAKE_SECONDS` (default 10, at least 5; also how often it looks for merged PRs), `PMJ_IDLE_STOP_MINUTES` (default 60; 0 never stops an agent), `PMJ_MANAGE_AGENTS` (default 1; 0 turns off starting, clearing and stopping, as before this change). `launch.sh` passes its own paths and tmux session name to the dispatcher.

Requirements:
- The Notion integration needs read and update content, read and insert comments, and user information without email addresses (`../README.md`, "Notion").
- The agents' GitHub App must be stored and installed on the repo (`../README.md`, "GitHub App"). Comments by the App, like those of any bot, are never forwarded.
- `launch.sh setup` must have set `core.hooksPath` in `~/pmj/repo`, so ticket worktrees run the pre-push hook. The dispatcher refuses to start otherwise.

## Run

```bash
cd ops/agents/dispatcher
bun src/main.ts --check   # settings, tokens, hook and data source; prints what it found
bun src/main.ts           # run; logs go to stderr
bun install && bun test   # tests (dev dependencies only)
bun run typecheck
```

It has no runtime dependencies. `launch.sh start` runs it in the tmux window `dispatcher` with the launcher's paths, and restarts it 15 seconds after any exit. Its log is `~/.local/state/pmj-agents/dispatcher.log`.

## Limits

- The first run records the board and acts on nothing. Tickets that were already Approved start only after the human sets them to Approved again.
- Notion says who edited a page last, not who changed which property. If the human and an agent both edit the same ticket within one poll, the dispatcher sees only the last editor.
- At most 25 Depends on per ticket: Notion's query returns 25 relations, and the dispatcher won't start a ticket with more.
- A worktree with uncommitted changes outside `_bmad-output/` is not removed; the lead is alerted instead. Tracked files in `_bmad-output/` are never deleted.
- `/clear` is typed into the tmux window as keys. If someone is typing in that window at the same moment, the keys mix.
- A session that never ends its turn, for example one waiting on a permission prompt nobody answers, stays `busy`: it is never cleared or stopped.

## Cost (ESTIMATE)

$0 a month. It uses no Claude usage and runs on the PC that already runs the agents. API calls per minute: 1 Notion query (100 tickets a page) and 2 for Decisions (146 rows, 100 a page), plus 1 Notion query after each turn of a ticket's owner, one user lookup per new editor, cached, one page per `add_backlog` or `propose_decision` and one write per reverted decision; on GitHub, 1 call per assigned ticket plus 3 per open PR, and 6 more per open PR to look for a merge every 10 seconds, so 30 with all three slots on open PRs, which is 1,800 an hour, plus 1 an hour for a new App token. On Telegram, one `getUpdates` per stopped agent every 10 seconds: at most 10 × 6 = 60 a minute. The Bot API is free.
Limits it stays under (FACT): Notion allows 180 requests a minute per connection on non-Business plans and about 3 queries a second ([request limits](https://developers.notion.com/reference/request-limits)); GitHub allows a GitHub App's installation at least 5,000 requests an hour ([rate limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api)).
