# pmj-dispatcher

A small Bun program with no LLM. Every 60 seconds it reads the Notion Tickets database and the agents' pull requests, applies the team's rules in plain code, and sends events to the agents' `pmj-events` channels (`../channel/`). It also routes agents' `message_agent` calls to each other.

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
| Done | Remove the ticket's worktree (the branch stays), free the slot, look at the queue again. |
| Dropped while a developer owns it | `ticket_dropped` to the developer, then as for Done. |
| The ticket's PR is merged | `pr_merged` to the owner, once. |
| New comments or reviews on the PR by a person who can write to the repo, not the machine account | `pr_comment` to the owner, with the text. |
| The PR targets another branch than the plan's release branch, or is closed without merging | Alert the lead, once. |

Events that can't be delivered, because the agent's session isn't running, wait in order and are retried every poll. The dispatcher never writes to GitHub, and never deletes a branch.

## Settings

| Where | What |
|---|---|
| `ops/agents/agents.toml`, `[dispatcher]` | `port` on 127.0.0.1 (8790), `notion_data_source` (the Tickets data source), `developers`, `product_owner`, `lead` |
| `ops/agents/agents.toml`, `[plans]` and each agent's `port` | release branch per Plan; each agent's channel port |
| `~/.config/pmj-agents/.env` (mode 600) | `NOTION_TOKEN` (the "PMJ agents" integration); `GH_TOKEN` (the machine account's token); optional `NOTION_HUMAN_USER_IDS` and `GITHUB_HUMAN_LOGINS`, comma-separated |
| `~/.config/pmj-agents/events-secret` (mode 600) | the secret shared with the channels, one line of at least 32 characters |
| `~/.local/state/pmj-agents/state.json` (mode 600) | what the dispatcher remembers: last statuses, the queue, slot assignments, PR feedback already sent, undelivered events. Written atomically. |

Environment overrides: `PMJ_REPO` (default `~/pmj/repo`), `PMJ_SLOTS_DIR`, `PMJ_CONFIG_DIR`, `PMJ_EVENTS_SECRET_FILE`, `PMJ_STATE_DIR`, `PMJ_ROSTER`, `PMJ_POLL_SECONDS` (default 60, at least 30).

Requirements:
- The Notion integration needs read and update content, read and insert comments, and user information without email addresses (`../README.md`, "Notion").
- `GH_TOKEN` must be the machine account's token, because comments by that account are never forwarded. A classic token with `public_repo` is enough.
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
- A worktree with uncommitted changes is not removed; the lead is alerted instead.

## Cost (ESTIMATE)

$0 a month. It uses no Claude usage and runs on the PC that already runs the agents. API calls per minute: 1 Notion query (100 tickets a page), plus one user lookup per new editor, cached; on GitHub, 1 call per assigned ticket plus 3 per open PR, so 8 with both slots on open PRs, which is 480 an hour.
Limits it stays under (FACT): Notion allows 180 requests a minute per connection on non-Business plans and about 3 queries a second ([request limits](https://developers.notion.com/reference/request-limits)); GitHub allows 5,000 requests an hour for a personal access token ([rate limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api)).
