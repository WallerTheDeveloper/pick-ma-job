import { describe, expect, test } from 'bun:test'
import { ConfigError, DEFAULT_DISPATCHER_URL, defaultSecretPath, loadConfig, type SecretFile } from '../src/config.ts'

const SECRET = 'a'.repeat(64)
const GOOD = { PMJ_AGENT_NAME: 'sofia', PMJ_EVENTS_PORT: '9101', PMJ_EVENTS_SECRET_FILE: '/tmp/secret' }

function reader(file: SecretFile | Error) {
  const paths: string[] = []
  const read = (path: string): SecretFile => {
    paths.push(path)
    if (file instanceof Error) throw file
    return file
  }
  return { paths, read }
}

describe('loadConfig', () => {
  test('reads a valid configuration', () => {
    const { paths, read } = reader({ text: `${SECRET}\n`, mode: 0o100600 })
    expect(loadConfig(GOOD, read)).toEqual({
      agentName: 'sofia',
      port: 9101,
      secret: SECRET,
      dispatcherUrl: DEFAULT_DISPATCHER_URL,
    })
    expect(paths).toEqual(['/tmp/secret'])
  })

  test('defaults the secret file to ~/.config/pmj-agents/events-secret', () => {
    const { paths, read } = reader({ text: SECRET, mode: 0o100600 })
    loadConfig({ PMJ_AGENT_NAME: 'sofia', PMJ_EVENTS_PORT: '9101' }, read)
    expect(paths).toEqual([defaultSecretPath()])
    expect(defaultSecretPath().endsWith('/.config/pmj-agents/events-secret')).toBe(true)
  })

  test.each([
    [{ ...GOOD, PMJ_AGENT_NAME: undefined }, 'PMJ_AGENT_NAME'],
    [{ ...GOOD, PMJ_AGENT_NAME: 'Bad Name' }, 'PMJ_AGENT_NAME'],
    [{ ...GOOD, PMJ_EVENTS_PORT: undefined }, 'PMJ_EVENTS_PORT'],
    [{ ...GOOD, PMJ_EVENTS_PORT: '80' }, 'PMJ_EVENTS_PORT'],
    [{ ...GOOD, PMJ_EVENTS_PORT: '70000' }, 'PMJ_EVENTS_PORT'],
    [{ ...GOOD, PMJ_EVENTS_PORT: '9101x' }, 'PMJ_EVENTS_PORT'],
    [{ ...GOOD, PMJ_DISPATCHER_URL: 'https://example.com/agent-message' }, 'PMJ_DISPATCHER_URL'],
  ])('refuses %p', (env, name) => {
    const { read } = reader({ text: SECRET, mode: 0o100600 })
    expect(() => loadConfig(env, read)).toThrow(ConfigError)
    expect(() => loadConfig(env, read)).toThrow(name)
  })

  test('refuses a secret file that group or others can read', () => {
    const { read } = reader({ text: SECRET, mode: 0o100640 })
    expect(() => loadConfig(GOOD, read)).toThrow('chmod 600')
  })

  test('refuses a short or multi-word secret', () => {
    expect(() => loadConfig(GOOD, reader({ text: 'short', mode: 0o100600 }).read)).toThrow('at least 32')
    expect(() => loadConfig(GOOD, reader({ text: `${SECRET} ${SECRET}`, mode: 0o100600 }).read)).toThrow('one line')
  })

  test('refuses a missing secret file without echoing its content', () => {
    const { read } = reader(new Error('ENOENT'))
    expect(() => loadConfig(GOOD, read)).toThrow('cannot read the secret file /tmp/secret')
  })
})
