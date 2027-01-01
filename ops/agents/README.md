# Agent team

Eleven BMAD agents run on a Windows PC, inside WSL2. Each agent is its own Claude Code session in a tmux window, works in its own git worktree, and talks to its human through its own Telegram bot in a private chat. The human gives the work and approves the steps in "Permissions" below.

Step 1, in place: the agents chat, read and research. Step 2 adds the ticket workflow, see "Workflow agents" below, and `dispatcher/`, which polls Notion and GitHub and starts the work. The launcher runs the dispatcher and gives every agent the pmj-events channel. The decisions behind it are D-115 to D-146 in the Notion database "Decisions" (Project Management → Decisions).

| Agent | BMAD skill | Model | Ask it for |
|---|---|---|---|
| lead | `bmad` | Sonnet | questions about the team and BMAD, and which agent to ask |
| mary | `bmad-agent-analyst` | Sonnet | market, domain and competitor research |
| john | `bmad-agent-pm` | Sonnet | requirements and PRDs |
| sally | `bmad-agent-ux-designer` | Sonnet | UX and visual design, and edits in Figma |
| winston | `bmad-agent-architect` | Opus | architecture and design decisions |
| sofia | `bmad-agent-po` | Sonnet | agent tickets |
| amelia-1, amelia-2, amelia-3 | `bmad-agent-dev` | Opus | implementing approved tickets |
| murat | `bmad-tea` | Sonnet | test strategy and test reviews |
| smithy | `bmad-toolsmith` | Opus | new agents and skills for the team |

The roster is `agents.toml`. Every agent follows `prompts/team-rules.md`, with `prompts/rules-workflow.md` or `prompts/rules-readonly.md` for its role. Its permission rules are `claude/agent-settings.json` plus `claude/role-workflow.json` or `claude/role-readonly.json`, merged into one file at each start.

`channel/` holds the pmj-events channel, which brings the dispatcher's events into each session and lets agents message each other with `message_agent`. See `channel/README.md`. `github/` holds the agents' GitHub App client (`app.ts`), and the `gh` wrapper and git credential helper that give workflow agents its tokens. See "GitHub App" below.

## Where things live (in WSL, user `pmj`)

| Path | Contents |
|---|---|
| `~/pmj/repo` | Clone of this repo. The launcher runs from here. |
| `~/pmj/agents/<name>` | The agent's git worktree, detached at `origin/master`. Each start moves it to the latest `origin/master` if it has no local changes and isn't on a branch that still exists on GitHub. |
| `~/pmj/slots/<name>` | Workflow agents only: the dispatcher's ticket worktrees for that agent, one per ticket. |
| `~/.config/pmj-agents/telegram-user-id` | The human's numeric Telegram user ID: the only account the bots accept. |
| `~/.config/pmj-agents/telegram/<name>/` | The agent's bot token (`.env`), allowlist (`access.json`) and `bot.pid`. Mode 700, and 600 for files. |
| `~/.config/pmj-agents/run/` | Each agent's rendered rules, merged settings, start script and MCP config (Notion tools, pmj-events), and the dispatcher's start script. |
| `~/.config/pmj-agents/.env` | Shared secrets: `NOTION_TOKEN`. Mode 600. |
| `~/.config/pmj-agents/github-app/` | The agents' GitHub App: `app.json` (client ID, installation, account name), `key.pem` (its private key) and `token.json` (the current one-hour token), for the dispatcher, the workflow agents' `gh` and git pushes. Mode 700, and 600 for files. |
| `~/.config/pmj-agents/events-secret` | The secret the dispatcher and the agents' channels share. `launch.sh setup` creates it. Mode 600. |
| `~/.local/state/pmj-agents/state.json` | The dispatcher's state: queue, slot assignments, undelivered events. Mode 600. |
| `~/.local/state/pmj-agents/dispatcher.log` | The dispatcher's log. |
| `~/.claude/.credentials.json` | Claude Code's sign-ins: the Claude account, and Sally's Figma sign-in under `mcpOAuth`. Mode 600. No agent may read or edit it. |
| `~/.local/state/pmj-agents/activity/<name>` | Whether the agent's session is busy or idle, and since when, written by `claude/hooks/activity.sh`. |

No secret is stored in the repo.

## One-time setup

**Windows (PowerShell as administrator)**
1. Run `wsl -l -v`. If it shows no Ubuntu on VERSION 2, run `wsl --install -d Ubuntu-24.04` and reboot. Below, `<distro>` is the Ubuntu name that `wsl -l -v` shows, for example `Ubuntu` or `Ubuntu-24.04`.
2. Keep the PC awake while plugged in: `powercfg /change standby-timeout-ac 0` and `powercfg /hibernate off`.

**Ubuntu (WSL)**
3. Turn on systemd by putting `[boot]` and `systemd=true` in `/etc/wsl.conf`, then run `wsl --shutdown` in Windows and reopen Ubuntu.
4. Create the team's user with `sudo adduser pmj`. Run every step below as `pmj` (`wsl -d <distro> -u pmj`).
5. Install the tools:
   - `sudo apt install -y git tmux python3 curl unzip`
   - Bun: `curl -fsSL https://bun.sh/install | bash`. Its installer adds Bun only to `~/.bashrc`, which a non-interactive shell skips. Also add `export BUN_INSTALL="$HOME/.bun"` and `export PATH="$BUN_INSTALL/bin:$PATH"` to `~/.profile`, because the launcher and the autostart task run in a login shell.
   - uv: `curl -LsSf https://astral.sh/uv/install.sh | sh`
   - Claude Code: `curl -fsSL https://claude.ai/install.sh | bash`
   - GitHub CLI, from GitHub's own apt repository ([instructions](https://github.com/cli/cli/blob/trunk/docs/install_linux.md)), as a user with `sudo`. Not Ubuntu's `gh` package: its 2.45/2.46 versions are broken by deprecated GitHub APIs.
     ```
     sudo mkdir -p -m 755 /etc/apt/keyrings
     curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg | sudo tee /etc/apt/keyrings/githubcli-archive-keyring.gpg >/dev/null
     sudo chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg
     echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" | sudo tee /etc/apt/sources.list.d/github-cli.list >/dev/null
     sudo apt update && sudo apt install -y gh
     ```
     If Ubuntu's `gh` is already installed, the same commands replace it with GitHub's current version.
   - Node.js 24 and Playwright's Chromium, for the agents that work on `web/`: see "Node.js and the web/ checks" below.
   - Check that all of them work in a login shell: `bash -lc 'git --version; tmux -V; bun -v; uv --version; claude --version; gh --version; node --version'`.
6. Clone the repo over HTTPS: `git clone https://github.com/WallerTheDeveloper/pick-ma-job.git ~/pmj/repo`. It is public, so cloning needs no credentials. Workflow agents push as the agents' GitHub App (step 13 below).
7. Run `cd ~/pmj/repo && claude` once. Sign in with the Claude Pro account, accept the folder trust prompt, then exit. Claude Code keys a worktree's trust on the main checkout, so this one prompt covers every agent's worktree.
   After `launch.sh setup` (step 10) has created `~/pmj/slots`, do the same there once: `cd ~/pmj/slots && claude`, choose **Yes, I trust this folder**, then `/exit`. Workflow agents add their ticket folder `~/pmj/slots/<name>` with `--add-dir`. Without this trust, Claude Code asks "Adding a new directory" at every start of Sofia and the Amelias, before the development channels prompt, with **No, exit** preselected. Trust given by starting Claude Code in a folder lasts and covers everything below it. The launcher reports that prompt and doesn't answer it.

**Telegram**
8. Get your numeric user ID from @userinfobot.
9. Create one bot per agent with @BotFather (`/newbot`), for example "PMJ Sofia". Keep the tokens private.

**Launcher**
10. `~/pmj/repo/ops/agents/launch.sh setup`. It asks for your Telegram user ID, installs the Telegram channel plugin (on only in agent sessions), Figma's plugin (on only for Sally), Notion's MCP server and the pmj-events channel, creates the events secret, sets the pre-push hook and credential helper, and creates the worktrees.
11. For each agent, run `launch.sh set-token <name>` and paste its token. Input is hidden. This also writes an allowlist with only your user ID, so no pairing step is needed.
12. In Telegram, open each bot and press **Start** once. A bot can't send the first message to someone who never started it.
13. **GitHub (workflow agents and the dispatcher):** register the agents' GitHub App and store it with `launch.sh set-github-app`: see "GitHub App" below.
14. **Notion:** see "Notion" below.
15. `launch.sh start`. It starts the dispatcher, if `NOTION_TOKEN` and the GitHub App are stored. Agents start when they are needed (see "Saving Claude usage"): write to any bot and that agent answers in about a minute. `launch.sh start --all` starts every agent at once. `launch.sh status` shows each window and whether its bot and channel are up. Then sign Sally in to Figma once: see "Figma" below.

**Autostart after reboot**
16. In Windows, open PowerShell as yourself (not as administrator) and create a logon task:
    ```powershell
    $action   = New-ScheduledTaskAction -Execute 'wsl.exe' -Argument "-d <distro> -u pmj -- bash -lc '~/pmj/repo/ops/agents/launch.sh start --hold'"
    $trigger  = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName 'PMJ agents' -Action $action -Trigger $trigger -Settings $settings -RunLevel Limited
    ```
    - `--hold` keeps the `wsl.exe` process running, so WSL doesn't stop the distro once no terminal is open.
    - The task runs when you log in to Windows, not at power-on. It opens a `wsl.exe` console window: leave it open, because closing it stops the team.
    - `-ExecutionTimeLimit ([TimeSpan]::Zero)` removes the time limit. A task's default limit is 72 hours ([ExecutionTimeLimit](https://learn.microsoft.com/en-us/windows/win32/taskschd/tasksettings-executiontimelimit)), after which Windows would end `--hold` and WSL would stop the team.
    - The trigger names only your own login, so no administrator prompt is needed. `schtasks /create /sc onlogon` fires for any user's login and fails with `Access is denied` without one.
    - Check it with `schtasks /query /tn "PMJ agents" /v /fo list`: Schedule Type `At logon time`, Stop Task If Runs X Hours and X Mins `Disabled`. Remove it with `schtasks /delete /tn "PMJ agents" /f`.

## Daily use

| Command | Does |
|---|---|
| `launch.sh status` | One line per agent: tmux window, bot, token, Notion tools, Figma plugin, pmj-events channel, model, and activity (`busy`, `idle`, `started` or `cleared`, with minutes since). Then the dispatcher: window and `/health`. |
| `launch.sh attach` | Opens the tmux session (detach with `Ctrl-b d`) |
| `launch.sh restart <name>` | Restarts one agent; `restart dispatcher` restarts the dispatcher |
| `launch.sh stop` | Stops the dispatcher and every agent |
| `launch.sh start` | Starts the dispatcher, which starts agents when they are needed |
| `launch.sh start <name>`, `start --all` | Starts one agent, or every agent, now |
| `launch.sh clear <name>` | Types `/clear` into a running agent's session. Prefer `/clear` in the agent's Telegram chat, which waits for the current turn to end. |

**Development channels prompt.** pmj-events isn't on Claude Code's channel allowlist during the research preview, so each agent loads it with `--dangerously-load-development-channels server:pmj-events`, and Claude Code asks for confirmation at every start. The launcher answers it, but only after it reads the warning on the agent's screen and finds no channel named except `server:pmj-events`. Otherwise it prints `answer it yourself` and leaves the prompt for you: run `launch.sh attach`, open the agent's window and choose **I am using this for local development**.

**Dispatcher.** It runs in the tmux window `dispatcher` and restarts 15 seconds after any exit. Check its settings and tokens with `cd ~/pmj/repo/ops/agents/dispatcher && bun src/main.ts --check`.

**Permissions.** `permission_mode` in `agents.toml` sets how an agent's session starts (D-178). Either way, a permission prompt also goes to that agent's Telegram chat, so you can approve or deny it from your phone.

| `permission_mode` | A step that no rule covers |
|---|---|
| `"auto"` (every agent) | Claude Code's [auto mode](https://code.claude.com/docs/en/permission-modes) decides: its safety check runs the step or refuses it and tells the agent why. After 3 refusals in a row, or 20 in a session, it asks you instead. |
| `"default"` (an entry without `permission_mode`) | You are asked. |

These rules hold in both modes:

| Step | What happens | Where it is set |
|---|---|---|
| `sudo`; editing, closing or reopening a pull request; writing through `gh api` | You are asked (D-179) | `ask` in `claude/agent-settings.json` |
| Adding a package; downloading a program, an archive or a browser; changing a file outside the agent's own folders and `/tmp` | You are asked (D-179) | `claude/hooks/ask_first.py`, a hook that reads each command before it runs |
| `pkill` and `killall` | Refused, because every agent runs as the same user (D-180) | `deny` in `claude/agent-settings.json` |
| Merging a pull request, force pushes, switching or deleting branches | Refused | `deny` in `claude/agent-settings.json` |

- The hook can't read the ticket, so it asks about every package an agent adds, also one the ticket names. Installing what the project already declares, such as `npm ci` or `pip install -r requirements.txt`, doesn't ask.
- Rules and the hook read a command as it is written, so a command in an unusual form can get past them. In auto mode, `autoMode` in `claude/agent-settings.json` tells the safety check about the same steps and bans. `cd ~/pmj/repo && claude --settings ~/.config/pmj-agents/run/<name>.settings.json auto-mode config` prints all rules the check gets.
- To take an agent out of auto mode, remove `permission_mode` from its `agents.toml` entry by PR, update to the latest `master` and restart the agent.

The same settings deny every agent its file tools on `~/.config/pmj-agents/`, which holds the bot tokens and other secrets, even if you approve. Claude Code also applies that rule to file commands it recognizes in Bash, such as `cat` and `head`, but not to every way a shell can read a file, so don't approve a command that touches that folder.

**What an agent session loads.** Only what the launcher gives it, through the settings file it writes from `claude/agent-settings.json`:
- **Telegram plugin.** `launch.sh setup` turns it off in the agents' user settings, and each agent's settings turn it back on. A plain `claude` run as `pmj`, such as the trust step (step 7), doesn't start it. Started there without a bot token, it fails, and Claude Code then skips it in every `pmj` session for 15 minutes, so agents started in that time have no Telegram.
- **Figma plugin.** Only for agents with `figma = true` (Sally): `launch.sh setup` turns it off in the user settings, and `claude/figma.json` turns it on in her settings. See "Figma" below.
- **Nothing from the Claude account.** `pmj` is signed in with your Claude account, and by default Claude Code also loads that account's claude.ai connectors, its synced plugins and skills, and the Artifact tool. The agents' settings turn all of these off, so an agent can't act through one of them as you.

Every agent is also denied file edits in `~/pmj/repo`, the clone the launcher runs from. Its launcher, pre-push hook, credential helper and `notion-mcp/run.sh` run as the agents' user, so an edit there would take effect at the next start. Agents work only in their own worktrees under `~/pmj/agents/` and `~/pmj/slots/`. As with the secrets folder, Bash commands aren't fully covered: don't approve a command that changes `~/pmj/repo`.

**Update to the latest `master`:** run `git -C ~/pmj/repo pull --ff-only`, then `launch.sh setup` and `launch.sh restart`.

**Add an agent:** add an entry to `agents.toml` (by PR), create a bot, then run `launch.sh setup`, `launch.sh set-token <name>` and `launch.sh start <name>`.

**Rotate a token:** send `/revoke` to @BotFather, then run `launch.sh set-token <name>` and `launch.sh restart <name>`.

## Saving Claude usage

The team shares one Claude Pro plan, so each of these keeps turns and context small. They need Claude Code 2.1.335 or later, and auto mode needs 2.1.345 or later from 16 February 2027; `launch.sh start` warns below 2.1.345 (`claude update`).

- **Model per agent.** `model` in `agents.toml` is passed as `--model`: Opus for winston, amelia-1, amelia-2, amelia-3 and smithy, Sonnet for the rest. Sonnet 5.5's API price per token is half of Opus 5.5's ($2 and $10 against $4 and $20 per million input and output tokens). `bmad-build-auto` runs its review subagents at the session's model (its `step-04-review.md`), so the Amelias' builds stay on Opus.
- **No start-up turn.** An agent starts without a prompt and sends no `online` message. It loads its skill when its first message or event of a session arrives.
- **Background features off.** `claude/agent-settings.json` sets `awaySummaryEnabled`, `promptSuggestionEnabled` and `idleCompaction` to `false`: no recap when you come back, no suggested next prompt, no compaction of an idle session. A long session still compacts automatically when its context is full.
- **Agents run only when needed.** The dispatcher starts an agent when an event or another agent's message waits for it, or when you write to its bot while it's stopped (the bot answers `Starting <Name>.` and the agent gets your message once it runs). It stops an agent after 60 minutes without a turn (`PMJ_IDLE_STOP_MINUTES`), unless the agent owns a ticket, has events waiting, or is being cleared. A stopped agent's next session starts with an empty context.
- **After a ticket (D-181, D-183, D-184).** When a ticket is Done or Dropped, its Amelia gets `ticket_closed`: she adds her unfinished work to the Tickets board as an Agent ticket in Draft with `add_backlog`, and keeps her context. Once that turn ends, two buttons appear in her Telegram chat:
  - `Clear context` saves unfinished work, then clears the context like `/clear`.
  - `Continue conversation` keeps the context, and only the clear button stays. New Approved tickets go to another Amelia, or wait on the board with a comment that says why.
  - Neither: her context stays until she is the only free Amelia for a new ticket, which then starts after a clear.

  In each case an hour idle ends it: she saves what is still unfinished, and the dispatcher stops her session. She gets that extra turn only if she had a turn since the last save. A clear or stop you didn't ask for is told in her chat without a sound, and the buttons go away with it.
- **The agents she messaged** while she held the ticket get `prepare_clear` instead: they save their unfinished work, and the dispatcher types `/clear` once that turn ends. An agent that still works with another Amelia on another ticket keeps its context. Events that arrive during any clear, such as the next `ticket_approved`, wait until it is done.
- **Build plans.** With the clear or stop after a ticket, the dispatcher deletes `_bmad-output/` in that Amelia's worktree, where BMAD keeps her build plans (D-155). They are of no use once the ticket is closed, and a leftover folder would keep her worktree off the latest `master`. The ticket worktree's copy is deleted with that worktree when the ticket closes.
- **`/clear` in Telegram.** Send `/clear` in an agent's chat: the agent asks the dispatcher to clear it, the dispatcher types `/clear` about a second after the turn ends, and the bot answers `Context cleared.` once it's done. A message you send before that still reaches the old context. To a stopped agent, the bot answers that its next conversation starts fresh anyway.

How it knows a session is idle: `claude/hooks/activity.sh` runs as a Claude Code hook (SessionStart, UserPromptSubmit, PreToolUse, Stop, StopFailure, Interrupt) and writes `busy`, `idle`, `started` or `cleared` with the time to `~/.local/state/pmj-agents/activity/<name>`. It prints nothing, so it adds nothing to the context. Details are in `dispatcher/README.md`.

## Workflow agents

Agents with `github = true` in `agents.toml` (Sofia and the Amelias) follow `.claude/skills/pmj-ticket-workflow`. Without asking, they may commit, push their own `agent/pmj-<n>-<slug>` or `agent/plan-<slug>` branch, open that branch's PR into the plan's release branch, run tests, and update their own Notion tickets. They never merge a PR and never push to `master`, `versions/*` or `release/*`. Every other agent keeps the step 1 rules: no push, no `gh`, no branch changes.

- **Release branches.** `[plans]` in `agents.toml` maps each Notion Plan to the release branch its PRs target, such as `v2.0.0-landing` to `release/v2.0.0`. The human creates each release branch on GitHub before approving the plan's first ticket, and merges it into `master`.
- **Pre-push hook.** `launch.sh setup` sets `core.hooksPath` of `~/pmj/repo` to `hooks/`, so every agent worktree runs `hooks/pre-push`. It refuses a push unless the current branch is `agent/pmj-<n>-<slug>` or `agent/plan-<slug>` and the push goes to that same branch without deleting or rewriting it. On GitHub, the ruleset "master push protection" refuses every push to `master`, `release/*` and `versions/*` except the human's (D-182).
- **Slots.** Each workflow agent also gets `~/pmj/slots/<name>` as a working directory (`--add-dir`), where the dispatcher puts its ticket worktrees.
- **Sofia's plan branch** stays checked out across restarts while it exists on GitHub. Delete it on GitHub after its PR is merged, and her next start returns her worktree to `master`.
- **Dispatcher.** `dispatcher/` polls Notion and GitHub every 60 seconds, and sooner after a merge or a turn of a ticket's owner, starts Approved tickets on a free Amelia once their dependencies are Done and their Touches are free, and sends the other ticket events. It reverts Approved, Changes Requested and Not Approved After PR when anyone but the human sets them. See `dispatcher/README.md`.

## Node.js and the web/ checks

All agents share one system-wide Node 24, installed once by the human. Agents don't install their own Node or browsers. Use Node 24 only: Node 26 doesn't start on this host (`libatomic.so.1` is missing), and Vitest doesn't support Node 23 or 25.

**Install (once)**
1. As a user with `sudo`, install Node 24 from NodeSource's apt repository ([NodeSource](https://github.com/nodesource/distributions)). The package includes npm:
   ```
   f=$(mktemp) && curl -fsSL https://deb.nodesource.com/setup_24.x -o "$f" && sudo -E bash "$f" && sudo apt install -y nodejs
   ```
2. As the same user, install the system libraries Chromium needs:
   ```
   sudo /usr/bin/npx -y playwright@1.66.1 install-deps chromium
   ```
3. As `pmj`, remove any other Node, because it would come before the system-wide one on PATH. For nvm, delete the `NVM_DIR` lines from `~/.bashrc`, then run `rm -rf ~/.nvm`. This also deletes every Node version and global npm package installed with nvm.
4. As `pmj` in a new terminal, download Chromium to `~/.cache/ms-playwright`, which every agent uses:
   ```
   npx -y playwright@1.66.1 install chromium
   ```
5. If the team is already running, run `launch.sh restart`, so running agents pick up the new PATH. It ends their current sessions, so do it when no agent is working.
6. Check it as `pmj`: `bash -lc 'command -v node npm; node --version'` prints `/usr/bin/node`, `/usr/bin/npm` and a 24.x version. An npm under `/mnt/` is the Windows one, which fails in WSL.

`1.66.1` is the Playwright version in `web/package-lock.json`. Each Playwright version needs its own Chromium build ([Playwright](https://playwright.dev/docs/browsers)), so when a ticket changes that version, its agent asks the human to run step 4 with the new version, and updates the version in this section.

**Run the checks** in the `web/` folder of your ticket worktree. `web/` is on `release/v2.0.0` until that branch is merged into `master`.

| Command | Does |
|---|---|
| `npm ci` | Installs the locked packages. Run it first in each new worktree. |
| `npm run typecheck` | Generates the route types and runs TypeScript |
| `npm run lint` | Runs ESLint |
| `npm test` | Runs the unit tests (Vitest) |
| `npm run build` | Builds the static site into `build/client` |
| `npm run e2e` | Runs the end-to-end tests (Playwright) against that build, so build first |

**Port 4173 is already in use.** `npm run e2e` starts its own preview server on `127.0.0.1:4173` and stops with an error if another server has the port. That is usually an `npm run preview` left running.
1. Find the process ID: `ss -ltnp 'sport = :4173'`.
2. Find the folder it runs in: `readlink /proc/<pid>/cwd`. The path names the agent and ticket, such as `~/pmj/slots/amelia-1/pmj-5/web`.
3. If it's in your own slot, stop it with `kill <pid>` and run the tests again.
4. If it's in another agent's slot, don't stop it: ask that agent with `message_agent`, or the human if the agent doesn't answer.

Don't change the port in `playwright.config.ts` to get around it. Stop every preview or dev server you started before you end your turn.

## GitHub App

The dispatcher and the workflow agents use GitHub as a private GitHub App, not as a person or a machine account (D-159). Commits, pushes, PRs and PR comments show the App's account, `<app name>[bot]`. The App belongs to the human's GitHub account and is installed only on this repo. It replaced the machine account `pmj-agents`.

How it works: `github/app.ts` signs in with the App's private key and gets an installation token, which GitHub ends after one hour ([GitHub](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/authenticating-as-a-github-app-installation)). It limits each token to this repo, keeps the current one in `token.json`, and replaces it five minutes before it ends. No long-lived GitHub token is stored.

One-time setup, signed in to GitHub as the owner of the repo:
1. Open https://github.com/settings/apps/new and fill in:
   - **GitHub App name:** for example `Pick Ma Job agents`. The name must be free on all of GitHub and can't be another account's name, so `pmj-agents` doesn't work. PRs show it in lower case with hyphens.
   - **Homepage URL:** `https://github.com/WallerTheDeveloper/pick-ma-job`.
   - **Webhook:** clear **Active**. The dispatcher polls, so nothing receives webhooks.
   - **Repository permissions:** **Contents** and **Pull requests**: Read and write. **Checks** and **Commit statuses**: Read-only, for `gh pr checks`. GitHub adds **Metadata**: Read-only by itself. Leave everything else at No access.
   - **Where can this GitHub App be installed?** Only on this account.
2. Click **Create GitHub App**. On its page, copy the **Client ID**, and under **Private keys** click **Generate a private key**. The browser downloads a `.pem` file.
3. In the App's left menu, open **Install App**, click **Install**, choose **Only select repositories** and pick `pick-ma-job`.
4. In WSL as `pmj`, run the command below with your client ID and the downloaded file. Windows folders are under `/mnt/c`:
   ```
   ~/pmj/repo/ops/agents/launch.sh set-github-app <client-id> '/mnt/c/Users/<you>/Downloads/<app>.private-key.pem'
   ```
   It checks the key, the installation and the permissions with GitHub, copies the key, makes the App the commit author in `~/pmj/repo`, and removes the machine account's old `GH_TOKEN`.
5. Delete the downloaded `.pem` file, then run `launch.sh restart dispatcher sofia amelia-1 amelia-2 amelia-3`.

- **Change its permissions:** save them on the App's page, accept them on the installation (https://github.com/settings/installations), then run `launch.sh set-github-app` again.
- **Replace the key:** generate a new one on the App's page, run `launch.sh set-github-app` with it, then delete the old key there.
- **Stop all access at once:** on https://github.com/settings/installations, open the App and click **Suspend**.
- The App has no Workflows permission, so GitHub refuses a push that changes `.github/workflows/`.

## Notion

Agents with `notion = true` in `agents.toml` (every agent but the lead) get Notion's MCP server as the tools `mcp__notion__*`. They read the Decisions database and the Knowledge pages with them, so every agent, the project's Claude threads and the human share one copy of each decision and document (D-139, D-144). It acts as the internal integration "PMJ agents", never as a person, so the dispatcher can tell agent edits from the human's. `notion-mcp/` pins the server version; `launch.sh setup` installs it, and `notion-mcp/run.sh` starts it with the token read from `~/.config/pmj-agents/.env`, so no Claude Code config file holds the token.

One-time setup:
1. At https://www.notion.so/profile/integrations, create an internal integration "PMJ agents" with read, update and insert content, read and insert comments, and user information without email addresses.
2. On the Project Management page, open `•••` → Connections and add "PMJ agents". Share nothing else with it. The Tickets and Decisions databases and the Knowledge pages are all under Project Management, so this one connection covers them.
3. In WSL as `pmj`, store the token at a hidden prompt:
   ```
   (umask 077; read -rsp 'Notion token: ' t; echo; printf 'NOTION_TOKEN=%s\n' "$t" >> ~/.config/pmj-agents/.env); chmod 600 ~/.config/pmj-agents/.env
   ```
4. `launch.sh setup`, then `launch.sh restart`. `launch.sh status` shows `on` in the NOTION column for every agent but the lead.

Reading tickets, decisions and pages runs without a prompt. Any agent adds a decision as Proposed, or an open question as Open, with the pmj-events tool `propose_decision`, without a prompt and without Notion write access; only the human sets Decided, Rejected or Superseded, and the dispatcher sets back anyone else's change (D-140). Workflow agents also update tickets and comments without a prompt, as `pmj-ticket-workflow` allows; for any other agent with the Notion tools, every change asks the human first. Deleting blocks, moving pages and changing the database's schema are denied outright in `claude/agent-settings.json`. Sofia's ticket store, which maps BMAD's tickets to the Tickets database, is `_bmad/custom/ticketing-store-config.toml`. Run `launch.sh setup` again after a pull that changes `notion-mcp/`.

## Figma

Agents with `figma = true` in `agents.toml` (Sally) get Figma's own Claude Code plugin, `figma@claude-plugins-official`. It brings Figma's remote MCP server (`https://mcp.figma.com/mcp`) as the tools `mcp__plugin_figma_figma__*`, and Figma's skills, such as `figma:figma-use`, which Figma requires before an edit. `launch.sh setup` installs the plugin and turns it off in user settings, and `claude/figma.json` turns it on in Sally's settings. Her rules are `prompts/rules-figma.md`. The decisions are D-147 to D-150.

- **Account.** Figma's remote server accepts only a browser sign-in, with no token or bot identity ([Figma](https://developers.figma.com/docs/figma-mcp-server/remote-server-installation)). Sally is signed in as your Figma account, so her edits show as yours in the file's version history (D-147). Before each agreed change she saves a named version.
- **File.** She works only in "Pick Ma Job" (`wLBrzLE4RAuWs35l4D788a`) (D-149). That limit is a rule in her prompt: the sign-in reaches every file your account can open.
- **Permissions.** Reads and the edit tools `use_figma`, `save_file_version` and `upload_assets` run without a prompt, because Sally agrees each change with you in Telegram first (D-148). Tools that spend Figma AI credits or Weave credits are denied. Any other Figma tool, such as `create_new_file`, asks you first.
- **Limits.** On the Starter plan an account gets 20 read calls a month; tools that write are exempt ([Figma](https://developers.figma.com/docs/figma-mcp-server/rate-limits-access/)). Figma doesn't say whether your other Figma clients, such as the Figma connector in Claude, share those 20. Whether to upgrade is the open question D-150.

One-time sign-in, after `launch.sh setup`:
1. `launch.sh start sally`, then `launch.sh attach` and open Sally's window.
2. Type `/mcp`, choose `plugin:figma:figma`, then **Authenticate**. Open the link it shows in your Windows browser, sign in to Figma and click **Allow access**.
3. The browser then opens `http://localhost:<port>/callback`, which WSL passes to Sally's session. If the browser can't open that page, copy its whole address and run `curl -s '<address>'` in another WSL terminal as `pmj` while Sally's window still waits.
4. `/mcp` shows figma as connected. Detach with `Ctrl-b d`.

Claude Code stores the sign-in in `~/.claude/.credentials.json` and refreshes it, so a restart needs no new sign-in ([Claude Code](https://code.claude.com/docs/en/mcp)). To sign Sally out, choose **Clear authentication** in the same `/mcp` menu. `launch.sh status` shows `on` in the FIGMA column once the plugin is installed; it can't tell whether Sally is signed in.

## Cost (ESTIMATE)

There are no new subscriptions: Telegram bots, the GitHub App, BMAD, tmux and Figma's plugin are free, and the agents use the Claude Pro plan that's already paid, so this costs $0 a month. Idle sessions use no Claude usage, and a start costs none: the first turn happens only when a message or an event arrives.

Claude usage, from the `/usage` screen of 2026-12-17 (FACT, from the human): 52% of the week used by day 3; by skill, `bmad-agent-dev` 12%, `bmad-agent-po` 7%, `bmad-agent-ux-designer` 5%, and `bmad-tea`, `bmad-agent-architect`, `bmad-agent-analyst`, `bmad-agent-pm` and `bmad-toolsmith` 4% each.
- **Models (ESTIMATE).** Assumes Pro counts usage in proportion to API price, which Anthropic doesn't publish. The skills moved to Sonnet (po, ux, tea, analyst, pm) add up to 7 + 5 + 4 × 3 = 24% of the week; at half the price per token that becomes 12%, so the week's usage falls by about 12 points, plus the lead's share, which `/usage` doesn't list by skill.
- **Clearing (ESTIMATE).** Each turn re-reads the whole context, mostly from the cache. A turn after a clear reads about S tokens (system prompt, rules and tools) instead of S + H (the conversation so far), so a cleared agent's turns cost S / (S + H) of what they did. With S = 30K and H = 150K, that is one sixth.
- **Start-up turns.** 11 fewer turns for each full start.

**Figma (ESTIMATE): $0 a month,** on the free Starter plan, while writing to the canvas is free during Figma's beta. After the beta, writing becomes a paid, usage-based feature at a price Figma hasn't published ([Figma](https://help.figma.com/hc/en-us/articles/39252411778583-Figma-MCP-server-FAQs)). A Professional Full seat, for 5,000 read calls a day instead of 20 a month, costs €20 a month billed monthly or €16 billed annually ([Figma](https://help.figma.com/hc/en-us/articles/27468498501527)).

The dispatcher uses no Claude usage and calls only free API tiers, so it adds $0 a month; its call volume is in `dispatcher/README.md`.
