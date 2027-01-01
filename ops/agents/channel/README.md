# pmj-events channel

A Claude Code [channel](https://code.claude.com/docs/en/channels-reference) for the agent team. Each agent session starts its own copy as an MCP server over stdio.

- **Events in.** The dispatcher POSTs to `http://127.0.0.1:$PMJ_EVENTS_PORT/event`, and the event reaches the agent's session as `<channel source="pmj-events" type="..." ticket="..." pr="...">text</channel>`.
- **Messages between agents.** The `message_agent(to, text)` tool POSTs `{from, to, text}` to the dispatcher's `/agent-message`, which delivers it to the other agent's channel as an `agent_message` event, starting that agent first if it is stopped. `from` is always this session's `PMJ_AGENT_NAME`, never a value Claude passes.
- **Clearing and backlog.** `clear_context()` POSTs `{from}` to the dispatcher's `/clear-request`; the dispatcher types `/clear` into this session once the turn ends. Agents call it when their human sends `/clear` or presses `Clear context` in Telegram. `keep_context()` POSTs `{from}` to `/keep-request`, which keeps the context after a ticket; agents call it when their human presses `Continue conversation`. `add_backlog(title, text, estimated_minutes)` POSTs `{from, title, text, estimatedMinutes}` to `/backlog`, which creates an Agent ticket in Draft and answers its URL. Agents call it on `ticket_closed`, `prepare_clear` and `Clear context`. `propose_decision(decision, kind, context)` POSTs `{from, kind, title, text}` to `/decision`, which adds a row to the Notion Decisions database as Proposed (kind `decision`) or Open (kind `question`) and answers "D-<n> <url>". Agents call it as soon as their human decides something. All these paths come from `PMJ_DISPATCHER_URL`.
- **No permission relay.** The server doesn't declare `claude/channel/permission`, so permission prompts go to the human over Telegram only.

`launch.sh` loads it for every agent with a `port` in `agents.toml`: `setup` installs it and creates the secret file, and `start` adds it to the agent's MCP config and passes `--dangerously-load-development-channels server:pmj-events`.

## HTTP

The server listens on `127.0.0.1` only.

| Request | Answer |
|---|---|
| `POST /event` with header `X-PMJ-Secret` and a JSON body (below) | `200 ok`, and the event goes into the session |
| `GET /health` | `200 ok`. Needs no secret. |
| A `Host` other than `localhost` or `127.0.0.1`, or any `Origin` header | `403`. This blocks web pages on the same machine, including DNS rebinding. |
| A missing or wrong `X-PMJ-Secret` | `403` |
| An invalid body | `400` with the reason |
| A body over 64 KB | `413` |

The event body:

```json
{
  "type": "status_changed",
  "ticket": "PMJ-12",
  "pr": 34,
  "text": "Status changed from Draft to Ready.",
  "meta": { "status": "Ready" }
}
```

- `type`: lowercase letters, digits and `_`, up to 32 characters. Required.
- `text`: the event's content, up to 16 KB. Required.
- `ticket`: letters, digits, `-` and `_`. Optional.
- `pr`: a number or a `https://github.com/<owner>/<repo>/pull/<n>` URL. Optional.
- `meta`: extra attributes for the `<channel>` tag. Optional. Claude Code drops keys that aren't letters, digits and `_`, so the server drops them first. It also drops `source`, which Claude Code sets itself, and any value that isn't a string or number of 1 to 512 characters on one line. `type`, `ticket` and `pr` always win over `meta` keys of the same name.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `PMJ_AGENT_NAME` | none, required | The agent's name from `agents.toml`. It becomes `from` in `message_agent`. |
| `PMJ_EVENTS_PORT` | none, required | The port for this agent, 1024 to 65535 |
| `PMJ_EVENTS_SECRET_FILE` | `~/.config/pmj-agents/events-secret` | File holding the secret shared with the dispatcher: one line of at least 32 characters, mode 600 |
| `PMJ_DISPATCHER_URL` | `http://127.0.0.1:8790/agent-message` | Must be `http` on `127.0.0.1` or `localhost`, because the secret goes with every call |

Keep `@modelcontextprotocol/sdk` on 1.x. Claude Code's v2 MCP runtime doesn't register a channel server that negotiates protocol revision 2026-07-28 ([source](https://code.claude.com/docs/en/mcp#push-messages-with-channels)), and 1.x can't negotiate it. A test checks this.

The secret is read from a file, so it never appears in a command line or the environment. With bad settings, the server writes the reason to stderr and exits 1. It never writes to stdout, which is the MCP transport.

## Develop

```bash
cd ops/agents/channel
bun install
bun test           # unit tests, plus an end-to-end test that runs the server over stdio
bun run typecheck
```

## Manual check on the PC

Run this as `pmj` in WSL, in the agent team's repo clone.

1. Install and create a secret:
   ```bash
   cd ~/pmj/repo/ops/agents/channel && bun install
   (umask 077; openssl rand -hex 32 > ~/.config/pmj-agents/events-secret)
   ```
2. Make a scratch folder with an `.mcp.json` for the channel:
   ```bash
   mkdir -p /tmp/pmj-events-test && cd /tmp/pmj-events-test
   cat > .mcp.json <<EOF
   {"mcpServers": {"pmj-events": {
     "command": "bun", "args": ["$HOME/pmj/repo/ops/agents/channel/src/server.ts"],
     "env": {"PMJ_AGENT_NAME": "lead", "PMJ_EVENTS_PORT": "8801"}
   }}}
   EOF
   ```
3. Start a test session there:
   ```bash
   claude --dangerously-load-development-channels server:pmj-events
   ```
   Answer the three prompts: trust the folder, **Use this MCP server**, and **I am using this for local development**.
4. From a second terminal, send an event with the secret. `printf` is a shell builtin and curl reads the header from stdin (`-H @-`), so the secret never appears in a command line that `ps` can show:
   ```bash
   printf 'X-PMJ-Secret: %s\n' "$(<~/.config/pmj-agents/events-secret)" \
     | curl -sS -H @- -d '{"type":"test","ticket":"T-1","text":"Hello from the dispatcher"}' \
       http://127.0.0.1:8801/event
   ```
   It prints `ok`, and the session shows `← pmj-events: Hello from the dispatcher`. Don't put the secret in a curl argument such as `-H "X-PMJ-Secret: $(cat …)"`: while curl runs, any user on the machine can read its arguments with `ps`.
5. Send one without the secret. It prints `forbidden` (HTTP 403), and nothing reaches the session:
   ```bash
   curl -sS -w ' %{http_code}\n' -d '{"type":"test","text":"no secret"}' http://127.0.0.1:8801/event
   ```
6. Exit the session and delete `/tmp/pmj-events-test`.

## Cost (ESTIMATE)

$0 a month: it runs locally on Bun with no paid service. Each event is one turn of the receiving agent, on the Claude Pro plan already paid.
