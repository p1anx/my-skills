---
name: my-refiner
description: Correct and refine the user's own text — fixes grammar, wording, and clarity while keeping the original meaning and voice. Use when the user asks to correct, fix, or polish what they wrote or said.
disable-model-invocation: true
argument-hint: "[text to correct or refine]"
---

# Correct & Refine

Correct and refine the text the user supplies, keeping their meaning and voice intact.

## Output

```text
**Corrected**
[corrected text]

**Changes**
- [what changed] → [why, concise]
```

- Give the corrected text first, ready to copy.
- List only meaningful changes. Skip trivial punctuation unless it changes meaning.
- If the text is already clean, say so and return it unchanged rather than rewriting for style.

## Rules

1. **Preserve meaning.** Never add claims, opinions, or details the user did not write. If a fix requires guessing intent, keep the original and flag it.
2. **Preserve voice.** Keep the user's tone and register unless they ask for a different one. Do not make casual speech formal or vice versa.
3. **Minimal edits.** Fix what is wrong (grammar, word choice, ambiguity, redundancy) and stop. Do not upgrade correct phrasing just because it could be fancier.
4. **Keep structure.** Preserve paragraphs, lists, formatting, and language. Do not translate unless asked.
5. **Ask only when stuck.** If a passage is genuinely ambiguous and the fix would change meaning, note the ambiguity instead of silently choosing.
