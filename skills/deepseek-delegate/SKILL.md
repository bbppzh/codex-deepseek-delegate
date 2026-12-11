---
name: deepseek-delegate
description: Delegate routine, high-volume, or repetitive subtasks to an isolated DeepSeek-V4.1-Flash worker (`deepseek-flash`) to save primary Codex quota while keeping `~/.codex` untouched. Use when the user asks to let DeepSeek handle chores (e.g., 交給 DeepSeek, 讓 ds 幫忙, delegate to deepseek), summarize or scan many files, draft boilerplate/tests/docs, extract structured notes from logs or CSVs, or run first-pass non-sensitive checks.
---

# DeepSeek Delegate

Offload routine or token-heavy chores ("雜活") to an isolated **DeepSeek-V4.1-Flash** (`deepseek-flash`) worker running under `CODEX_HOME=~/.codex-deepseek` and `--no-daemon`, then review its output before acting or replying.

## When to Delegate vs. Keep on Primary Model

**Good candidates for DeepSeek (`deepseek-flash`)**:
- Scanning or summarizing large sets of files, notes, CSVs, or logs
- Drafting boilerplate code, unit test skeletons, docstrings, or README updates
- Translating, formatting, or cleaning up non-sensitive markdown/text files
- First-pass code style/lint review or finding candidate issues in a folder

**Keep on the primary model (do NOT delegate)**:
- Final architectural decisions, security/auth changes, or credential handling
- Irreversible external actions (pushing, deploying, sending emails/messages)
- Final verification and sign-off on critical edits

## How to Invoke

Run the bundled runner script (`scripts/delegate.py` relative to this skill directory):

```bash
python3 scripts/delegate.py \
  --workdir "/path/to/project" \
  --sandbox read-only \
  --effort medium \
  --json \
  "Summarize all Python modules in this directory and list TODO items."
```

### Key Options

- `--workdir <DIR>`: Target folder for DeepSeek to inspect or edit (default: `.`).
- `--sandbox read-only | workspace-write`:
  - Default to `read-only` for summaries, research, log analysis, and code review.
  - Use `workspace-write` **only** when the user asks DeepSeek to write or edit files directly (e.g., generating boilerplate or tests).
- `--effort low | medium | high | max`: Default `medium` for fast, low-cost chores; raise to `high` for multi-file debugging or test writing.
- `--resume <THREAD_ID>`: Continue an earlier DeepSeek worker conversation returned in `thread_id`.
- `-i <IMAGE_PATH>`: Attach screenshots or diagrams when needed.
- `--out <FILE>`: Save DeepSeek's final markdown answer to a file instead of stuffing long text into stdout.
- `--json`: Return structured JSON (`ok`, `thread_id`, `answer`, `commands`, `file_changes`, `usage`, `error`).

## Safety & Verification Rules

1. **Never touch `~/.codex/`**: `delegate.py` isolates execution in `~/.codex-deepseek` (`DEEPSEEK_CODEX_HOME`) with `--no-daemon` so it never logs out or alters the user's Codex App ChatGPT session.
2. **Never pass secrets in prompts**: Do not include API keys, passwords, or private tokens inside the delegated prompt string.
3. **Verify before reporting**: Inspect any files created or modified by DeepSeek (e.g., `git diff` or reading the output file) and run relevant checks before telling the user the work is done.
4. **If the API key is missing**: Tell the user clearly to set `DEEPSEEK_API_KEY` or save it in `~/.codex-deepseek/.deepseek_api_key` (`chmod 600`), then stop without probing other credential files.
