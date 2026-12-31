# Telling your agents about bmaya

An agent uses `bmaya` when it knows about it. A skill is how it knows: one `SKILL.md` file with a few lines on when to reach for the tool and how to start, in a format most agents share ([agentskills.io](https://agentskills.io)). The rest it reads from `bmaya guide` when the work needs it.

There are two, installed together: `bmaya` says which command does what, `bmaya-craft` how to work so that a model, a rig or a skin is not sent back: what to write down before the first edit, how to check each version, what to do before showing it.

```bash
bmaya install --agents
```

## Who gets it

| Folder | Agents |
|---|---|
| `~/.agents/skills` | Codex, Cursor, Gemini CLI, GitHub Copilot, OpenCode, Amp, Goose, Windsurf, Zed, pi and most others |
| `~/.claude/skills` (or `CLAUDE_CONFIG_DIR`) | Claude Code |
| `~/.gemini/config/skills` | Antigravity |
| `~/.continue/skills` | Continue |
| `~/.hermes/skills` | Hermes |
| `~/.openclaw/skills` | OpenClaw |
| `~/.trae/skills` | Trae |

The first folder always gets the skill. The others get it only when the agent is on this machine. An agent sees a new skill in its next session.

For an agent that is not in the table, or for one project only, name the skills folder:

```bash
bmaya install --agents .claude/skills
```

## Updates and your own changes

`bmaya install`, which you run after every update, also brings these copies up to date. A folder you named yourself is not remembered: run the command with it again.

You may change a copy. `bmaya install` then leaves it alone and says so. `bmaya install --agents` puts ours in its place and keeps your text next to it as `SKILL.md.old`.

`bmaya doctor` lists the copies: up to date, from another bmaya, changed by hand, or not there. `bmaya uninstall --agents` removes them, except those you changed.
