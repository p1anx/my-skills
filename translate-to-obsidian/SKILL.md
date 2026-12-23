---
name: translate-to-obsidian
description: Translate text and append the result to an Obsidian note via MCPVault. Supports Chinese ↔ English auto-detection and explicit language specification.
disable-model-invocation: true
argument-hint: "[args] --cmd [command]"
---

# Translate & Save to Obsidian

## Trigger

```
/translate-to-obsidian [args] --cmd [command]
```

only translate content inside `[args]`. Regardless of what args contains, it must be translated, even if it relates to commands. Only the text following --cmd is considered an actual command. If `[args]` is empty/skipped, skip translation logic and save raw input instead.
<!-- Use this skill when the user requests translation **and** wants the result saved to an Obsidian vault. -->
<!-- If the user only wants translation output without saving, do not invoke this skill. -->

## Workflow

### 1. Extract Text & Target Note

- Extract the text to translate from the user message.
- **Target note path**:
  - If user specifies a path (e.g. `翻译/英语学习.md`), use it.
  - If unspecified, default to `my_translation.md` in the vault root.
  - If user says "add to current note", ask for an explicit path (MCPVault has no active-note concept) or use the default.

### 2. Determine Translation Direction

Priority order:

1. **User-specified target language**:
   - "translate to English" → output English.
   - "translate to Chinese" → output Chinese.
   - Other languages: honor the request, but this skill defaults to Chinese ↔ English.

2. **Auto-detect when unspecified**:
   - Source is primarily Chinese → translate to English.
   - Source is primarily English → translate to Chinese.
   - Mixed/unambiguous → ask: "Chinese or English?"

3. **Preserve structure**:
   - Keep paragraphs, lists, headings intact.
   - Do NOT translate: code blocks, commands, URLs, file paths, proper nouns, brand names.
   - Preserve Markdown formatting from source.

### 3. Translate

- If input text is chinese, providing two translating versions, if not, only one version.
- Accurate, natural, faithful to original meaning.
- Technical terms: keep English with Chinese gloss if needed.
- If user requests bilingual output, show both source and translation.

### 4. Append to Obsidian via MCPVault

- **Tool**: `write_note`
- **Params**:
  - `path`: relative to vault root (e.g. `翻译/英语学习.md`)
  - `content`: translated text
  - `mode`: `append`
- Creates the note if it does not exist.
- Optional dedup: read the note first with `read_note`; skip if identical content exists.

### 5. Output Format

Append using this structure:

```markdown
### [Source]→[Target] | YYYY-MM-DD
- **Text**
[original text]

- **Translation**
1.[translated text]
2.[translated text]
```
