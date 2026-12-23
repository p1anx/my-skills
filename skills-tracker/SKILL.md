---
name: skills-tracker
description: Reports which skills, hooks, rules, plugins, and MCP tools were activated in the current Claude Code conversation. Use when the user asks "what was used", "which skills ran", "show me what fired", or invokes /usage-tracker.
disable-model-invocation: true
argument-hint: "[session]"
---

# Skills Tracker

Report which skills, hooks, rules, plugins, and MCP tools were activated in the current conversation.

## Arguments

- Empty: report the **last exchange** — the user prompt and Claude response immediately before this command.
- `session` or `--session`: report the **entire conversation** since session start or the last `/clear`.

Parse `$ARGUMENTS`; treat any value other than `session` / `--session` as empty.

## Detection

Scan the conversation context and collect unique items, sorted alphabetically.

### Skills

- `<command-name>` tags: take the value with any leading `/` stripped (e.g. `superpowers:brainstorming`).
- `Skill` tool calls: take the invoked skill name.

### Hooks

In `<system-reminder>` text, find hook notices and take the event name before `hook`:

- `<Event> hook additional context`
- `<Event>:<subtype> hook success`

Normalize to lowercase kebab-case: `SessionStart` → `session-start`, `UserPromptSubmit` → `user-prompt-submit`. Drop any `:<subtype>` part.

### Rules

In `<system-reminder>` blocks containing `# claudeMd`, inspect `Contents of <path>` lines and similar file references:

- `<path>/.claude/rules/<name>.md` → `<name>`
- `<path>/CLAUDE.md` → `CLAUDE.md (user)` under the home `.claude/` directory, `CLAUDE.md (project)` for project files

Rules are session-scoped, so include all loaded rules in both scopes.

### Plugins

Detect plugin names from:

- `<system-reminder>` blocks with `# MCP Server Instructions` and `## <plugin-name>` headings
- `<available-deferred-tools>` names matching `mcp__<plugin>__<tool>`
- Colon-prefixed skill names `plugin:skill`, whether available or invoked

Classify each plugin:

- **Active**: had at least one skill invoked (from Skills). Record those skill names.
- **Tools-only**: appeared only via MCP instructions or deferred tools, with no skill invoked.

An active plugin is never listed as tools-only.

### MCP Tools

Scan actual tool calls for names matching `mcp__<server>__<tool>`. This tracks invocation, not availability.

- Extract `<server>` and the tool name after the second `__`.
- Keep unique `(server, tool)` pairs, grouped by server; sort servers and tools alphabetically.

## Scope

- **Default**: include only items from the last exchange; exclude the `/usage-tracker` invocation and its output.
- **Session**: include items from the whole conversation.

Rules always include every loaded rule.

## Output

Follow this format exactly. Do not wrap the output in a code block or add any other text.

```text
[Header]  [N skills | N hooks | N rules | N plugins | N mcp tools]
--------------------------------------------------------------
Skills:     skill1, skill2
Hooks:      hook1, hook2
Rules:      rule1, rule2,
            rule3
Plugins:    active-plugin (skill1, skill2)
            tools-only-plugin1*, tools-only-plugin2*
MCP Tools:  server1 (tool1, tool2)
            server2 (tool3)

* tools only (no skills invoked)
```

Rules:

- Header: `Last Prompt Usage` (default) or `Session Usage` (session flag).
- Counts: number of unique listed items. Use singular for 1: `1 skill`, `1 hook`, `1 rule`, `1 plugin`, `1 mcp tool`.
- Empty category: `(none)`.
- Sort items alphabetically. Wrap long lists to the next line, indented to align with the first item.
- Plugins: one active plugin per line, with its invoked skills in parentheses. Tools-only plugins go on one comma-separated line, each suffixed with `*`. Include the blank line and `* tools only (no skills invoked)` legend only when tools-only plugins exist.
- MCP Tools: one server per line, tools in alphabetical order in parentheses.
