# Set up a coding agent

## Nothing to turn on

The plugin turns itself on when it finds an environment variable that a coding
agent sets, such as `CLAUDECODE`. [](options.md) has the list. The first line of
the run says which one it found.

`PYTEST_AGENT_NO_AUTODETECT=1` stops that. `--agent` or `PYTEST_AGENT=1` turns
the plugin on without an agent.

## Give the agent the skill

An agent that does not know the plugin still gets a short, true result. An agent
that knows it uses `digest` and `watch`. The repository has a skill for that,
[SKILL.md](https://github.com/nixidae/pytest-agent/blob/main/SKILL.md). For
Claude Code, put it in your project:

```sh
mkdir -p .claude/skills/pytest-agent
curl --location --output .claude/skills/pytest-agent/SKILL.md \
  https://raw.githubusercontent.com/nixidae/pytest-agent/main/SKILL.md
```

Another agent can read the same file from its own instructions.

## What the agent cannot do

pytest refuses to start when its output goes straight into `head`, `tail`,
`grep` or a program like them. [](pipe-guard.md) says why. The
refusal tells the agent what to do instead.

This holds for each run in an environment with the plugin, also with agent mode
off.
