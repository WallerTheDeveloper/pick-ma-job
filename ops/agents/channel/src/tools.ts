// The channel's tools. They call the dispatcher on this machine:
//   message_agent  a message to another agent
//   clear_context  clear this agent's own context once the current turn ends
//   keep_context   keep this agent's own context after a ticket
//   add_backlog    keep unfinished work as an Agent ticket in Draft
//   propose_decision  add a decision as Proposed, or an open question as Open, to Notion Decisions

import {
  buildAgentMessage,
  buildBacklog,
  buildDecision,
  MAX_DECISION_CHARS,
  dispatcherEndpoint,
  EventError,
  MAX_TITLE_CHARS,
  postToDispatcher,
  sendAgentMessage,
} from './core.ts'

export type ToolContext = {
  agentName: string
  dispatcherUrl: string
  secret: string
  fetchImpl?: typeof fetch
}

export type ToolResult = { content: { type: 'text'; text: string }[]; isError?: boolean }

export const TOOLS = [
  {
    name: 'message_agent',
    description:
      'Send a message to another agent of the team, by its roster name (for example "sofia" or "amelia-1"). ' +
      'The dispatcher delivers it to that agent as a pmj-events event of type agent_message, and starts that agent first if it is stopped. ' +
      'Your own name is added as the sender. This does not reach your human: use the Telegram reply tool for that.',
    inputSchema: {
      type: 'object',
      properties: {
        to: { type: 'string', description: 'Roster name of the agent to message' },
        text: { type: 'string', description: 'The message' },
      },
      required: ['to', 'text'],
    },
  },
  {
    name: 'clear_context',
    description:
      'Clear your own conversation context. Call it only when your human sends /clear or "Clear context" in Telegram. ' +
      'The dispatcher types /clear into your session once this turn ends; events that arrive meanwhile wait for it.',
    inputSchema: { type: 'object', properties: {} },
  },
  {
    name: 'keep_context',
    description:
      'Keep your own conversation context after a ticket. Call it only when your human sends "Continue conversation" in Telegram. ' +
      'The dispatcher tells your human, and gives no new ticket to you until your context is cleared.',
    inputSchema: { type: 'object', properties: {} },
  },
  {
    name: 'add_backlog',
    description:
      'Keep a piece of unfinished work as an Agent ticket in Draft status on the Notion Tickets board, ' +
      'where Sofia can complete it later. One call per piece of work. Returns the page URL.',
    inputSchema: {
      type: 'object',
      properties: {
        title: { type: 'string', description: `Ticket name, one line, at most ${MAX_TITLE_CHARS} characters` },
        text: {
          type: 'string',
          description: 'What is left to do, why, and what you already know or decided. Blank lines separate paragraphs.',
        },
        estimated_minutes: {
          type: 'integer',
          minimum: 1,
          description:
            'Estimated time: the minutes an agent of this team needs from starting the work until its PR is open, not the time of a human developer. ' +
            'Finished tickets took 1 to 6 minutes (small), 3 to 19 (medium) and 34 to 43 (large). Add the length of any long run the work needs.',
        },
      },
      required: ['title', 'text', 'estimated_minutes'],
    },
  },
  {
    name: 'propose_decision',
    description:
      'Record a decision your human made with you, or an open question for them, as a new row in the Notion Decisions database. ' +
      'A decision is added as Proposed and a question as Open; only your human sets Decided, Rejected or Superseded. ' +
      'Call it right after your human decides something, before you act on it. Returns the D-number and page URL.',
    inputSchema: {
      type: 'object',
      properties: {
        decision: {
          type: 'string',
          description: `The decision or question as one line, at most ${MAX_DECISION_CHARS} characters, for example "The landing page ships without a sign-up form."`,
        },
        kind: { type: 'string', enum: ['decision', 'question'], description: 'decision (default) or question' },
        context: {
          type: 'string',
          description: 'Optional: why, what it replaces (D-numbers), and where it came from. Blank lines separate paragraphs.',
        },
      },
      required: ['decision'],
    },
  },
] as const

function failure(text: string, err: unknown, ctx: ToolContext): ToolResult {
  const reason = err instanceof EventError ? err.message : `the dispatcher is unreachable at ${ctx.dispatcherUrl}`
  return { content: [{ type: 'text', text: `${text}: ${reason}` }], isError: true }
}

export async function callTool(name: string, args: unknown, ctx: ToolContext): Promise<ToolResult> {
  switch (name) {
    case 'message_agent':
      try {
        const message = buildAgentMessage(ctx.agentName, args)
        await sendAgentMessage(ctx.dispatcherUrl, ctx.secret, message, ctx.fetchImpl)
        return { content: [{ type: 'text', text: `sent to ${message.to}` }] }
      } catch (err) {
        return failure('not sent', err, ctx)
      }
    case 'clear_context':
      try {
        await postToDispatcher(
          dispatcherEndpoint(ctx.dispatcherUrl, '/clear-request'),
          ctx.secret,
          { from: ctx.agentName },
          ctx.fetchImpl,
        )
        return { content: [{ type: 'text', text: 'Your context is cleared once this turn ends.' }] }
      } catch (err) {
        return failure('not cleared', err, ctx)
      }
    case 'keep_context':
      try {
        await postToDispatcher(
          dispatcherEndpoint(ctx.dispatcherUrl, '/keep-request'),
          ctx.secret,
          { from: ctx.agentName },
          ctx.fetchImpl,
        )
        return { content: [{ type: 'text', text: 'Your context stays. The dispatcher told your human.' }] }
      } catch (err) {
        return failure('not kept', err, ctx)
      }
    case 'add_backlog':
      try {
        const backlog = buildBacklog(ctx.agentName, args)
        const url = await postToDispatcher(dispatcherEndpoint(ctx.dispatcherUrl, '/backlog'), ctx.secret, backlog, ctx.fetchImpl)
        return { content: [{ type: 'text', text: `added as a Draft ticket: ${url}` }] }
      } catch (err) {
        return failure('not added', err, ctx)
      }
    case 'propose_decision':
      try {
        const decision = buildDecision(ctx.agentName, args)
        const created = await postToDispatcher(dispatcherEndpoint(ctx.dispatcherUrl, '/decision'), ctx.secret, decision, ctx.fetchImpl)
        return { content: [{ type: 'text', text: `added to Decisions: ${created}` }] }
      } catch (err) {
        return failure('not added', err, ctx)
      }
    default:
      throw new Error(`unknown tool: ${name}`)
  }
}
