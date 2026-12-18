# AGENTS.md

This repository contains custom skills — context files that extend AI agent capabilities for specific workflows.

## Core
- concise without losing key points
## Guidelines

- **language**: Using English to write skills.
- **disable-model-invocation** All skills set to `true`.
- **Be specific about triggers.** Describe when the agent should invoke the skill (e.g., "when the user asks to translate a note and save it to Obsidian").
- **Keep it self-contained.** All necessary context, instructions, and references should be in the skill files.
- **Use clear, imperative language.** The agent reads these instructions directly, so be explicit about expected behavior.
- **Document dependencies.** Note any required MCP servers, tools, or external services the skill depends on.

## README.md

Keep `README.md` short and in the same shape when you add, rename, or remove a skill.


