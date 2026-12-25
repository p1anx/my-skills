# My skills

Custom skills for Claude Code. Each skill is a folder with a `SKILL.md` file. You invoke a skill by typing its slash command.

## Skills

| Skill | What it does | Requires |
| --- | --- | --- |
| `my-refiner` | Corrects and refines your text while keeping meaning and voice. | Nothing |
| `my-translator` | Switches the session into Chinese ↔ English translation mode. | Nothing |
| `translate-to-obsidian` | Translates text and appends the result to an Obsidian note. | Obsidian MCP tools (`read_note`, `write_note`) |
| `usage-tracker` | Reports which skills, hooks, rules, plugins, and MCP tools were used in a conversation. | Nothing |

Every skill sets `disable-model-invocation: true`. Claude never invokes a skill on its own, so type the slash command yourself.

## Load the skills

Run the link script from the repository root:

```bash
scripts/link-skills.sh
```

The script creates a symlink for each skill in `~/.claude/skills/`. The symlinks point at this repository, so edits take effect after you restart Claude Code.

To link the skills into the current project only, pass `--project`. The script then writes to `.claude/skills/` instead.

To remove the symlinks, run:

```bash
scripts/link-skills.sh --remove
```

## Use a skill

Type the slash command, then the text to translate:

```text
/my-translator 今天天气很好。
/translate-to-obsidian 今天天气很好。 翻译/英语学习.md
```

`translate-to-obsidian` takes an optional note path. Without a path, it appends to `my_translation.md` in the vault root.

## Add a skill

1. Create `<skill-name>/SKILL.md` with `name` and `description` frontmatter.
2. Follow the conventions in [AGENTS.md](AGENTS.md).
3. Rerun `scripts/link-skills.sh` and restart Claude Code.
