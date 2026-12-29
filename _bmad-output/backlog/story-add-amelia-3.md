---
id: 21
type: story
title: "Add Amelia 3 to the agent team"
covers: []
context: [ops/agents/agents.toml, ops/agents/README.md, ops/agents/launch.sh, ops/agents/tests/test_roster.py, ops/agents/dispatcher/test/config.test.ts]
after: []
refined: true
hitl: false
risk: medium
tracker_id: PMJ-46
remote: https://app.notion.com/p/T03-Add-Amelia-3-to-the-agent-team-445012c7399b81d4b93bc740e477cf7b
---

# Add Amelia 3 to the agent team

## Description

The human wants more tickets worked on in parallel, so the team gets a third developer (D-162, Decided). This ticket adds amelia-3 to the roster and the dispatcher's developer list. D-162 changes the developer count in D-125 and D-129 from two to three, and adds Amelia 3 to the Opus agents in D-134.

## Design

Smithy wrote the change as a patch against master `fe68764`: `/home/pmj/pmj/agents/smithy/_bmad-output/amelia-3.patch`. Apply it with `git apply` on the ticket branch. It also applies to release/agent-team (checked 2026-12-29).

If the file is gone or unreadable, make the change by hand:

- `ops/agents/agents.toml`: add an `[[agent]]` entry `amelia-3`, the same as `amelia-2` but with display "Amelia 3" and port 8813. Add "amelia-3" to `[dispatcher] developers`.
- `ops/agents/README.md`: the team has eleven agents; name amelia-3 with the other developers, including the Opus list and the restart command; a full start saves 11 start-up turns.
- `ops/agents/launch.sh`: add amelia-3 to the restart command in the `set-github-app` message.
- `ops/agents/tests/test_roster.py` and `ops/agents/dispatcher/test/config.test.ts`: expect the new roster.

Out of scope: fixing the three failing tests named below, creating the Telegram bot and running the launcher (the human does both).

The human has applied the same patch, uncommitted, in `~/pmj/repo`, so Amelia 3 may be running before this is merged. Nobody edits that clone.

## Acceptance Criteria

- **REQ-01:** `agents.toml` shall define `amelia-3` like `amelia-2`, with display "Amelia 3" and port 8813.
- **REQ-02:** The `[dispatcher] developers` list shall contain "amelia-1", "amelia-2" and "amelia-3".
- **REQ-03:** The README and the `set-github-app` message shall include amelia-3 wherever they list the developers.
- **REQ-04:** WHEN the dispatcher tests run, all of them shall pass.
- **REQ-05:** WHEN `pytest ops/agents/tests` runs, no test shall fail except the three named in Notes.

## Notes

- Tests that may fail, as Smithy saw on master without the patch:
  - `test_repo_plans_map_each_plan_to_its_release_branch`: it doesn't expect the "agent-team" plan. release/agent-team lacks that plan, so it may pass there.
  - `test_launch.py::test_agents_load_the_channel_and_the_launcher_answers_its_prompt` and `test_launch.py::test_the_dispatcher_runs_in_its_own_window_and_restarts`: they expect "down", but the running team uses those ports.
- Smithy ran the dispatcher tests with the patch: 138 of 138 passed.
- Check beyond the criteria: every agent's port stays unique (the roster test covers it).
- Source: the agent ticket Smithy asked for; the human confirmed it in Telegram on 2026-12-29.
