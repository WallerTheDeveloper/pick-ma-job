// The channel's one tool: message_agent, which sends a message to another agent through the dispatcher.

import { buildAgentMessage, EventError, sendAgentMessage } from './core.ts'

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
      'The dispatcher delivers it to that agent as a pmj-events event of type agent_message. ' +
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
] as const

export async function callTool(name: string, args: unknown, ctx: ToolContext): Promise<ToolResult> {
  if (name !== 'message_agent') throw new Error(`unknown tool: ${name}`)
  try {
    const message = buildAgentMessage(ctx.agentName, args)
    await sendAgentMessage(ctx.dispatcherUrl, ctx.secret, message, ctx.fetchImpl)
    return { content: [{ type: 'text', text: `sent to ${message.to}` }] }
  } catch (err) {
    const reason =
      err instanceof EventError ? err.message : `the dispatcher is unreachable at ${ctx.dispatcherUrl}`
    return { content: [{ type: 'text', text: `not sent: ${reason}` }], isError: true }
  }
}
