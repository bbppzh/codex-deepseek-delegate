# codex-deepseek-delegate

A lightweight Codex Skill that lets **Codex App / Codex CLI (GPT)** delegate routine, high-volume subtasks ("雜活") to an isolated **DeepSeek-V4.1-Flash (`deepseek-flash`)** worker—saving your primary ChatGPT Plus / Pro quota without ever interfering with `~/.codex/`.

讓 **Codex App（GPT）** 把繁瑣、大量讀檔、寫草稿或整理資料等「雜活」派給獨立隔離的 **DeepSeek-V4.1-Flash** 分身處理，完全不會動到你原本 `~/.codex` 的登入狀態或設定。

---

## Why This Exists

- **Quota-smart delegation**: Keep GPT for high-stakes reasoning, planning, and final verification; offload bulk file scanning, log summarization, boilerplate/test drafting, and formatting to `deepseek-flash` via DeepSeek's official Responses API (`https://api.deepseek.com`).
- **Strict isolation (`CODEX_HOME` + `--no-daemon`)**: Runs DeepSeek in `~/.codex-deepseek` instead of `~/.codex`, preventing `forced_login_method` or OAuth session conflicts that can log out Codex Desktop App.
- **Zero external dependencies**: Pure Python 3 standard library (`delegate.py`).
- **Safe defaults**: Defaults to `--sandbox read-only` and `--effort medium`; escalates to `workspace-write` only when file modifications are requested.

---

## Architecture

```text
Codex App (GPT, ~/.codex)
   │
   │  triggers skill: deepseek-delegate
   ▼
scripts/delegate.py
   ├── sets CODEX_HOME=~/.codex-deepseek (auto-bootstraps config if missing)
   ├── passes --no-daemon (isolated from Codex App's shared daemon)
   └── executes: codex --no-daemon exec --json ...
          │
          ▼
DeepSeek-V4.1-Flash (deepseek-flash @ api.deepseek.com/responses)
   │
   └── returns structured JSON / markdown summary + thread_id back to Codex App
```

---

## Installation

### Option 1: Install via `skills` CLI

```bash
npx skills add bbppzh/codex-deepseek-delegate
```

### Option 2: Manual Install for Codex App / Codex CLI

```bash
git clone https://github.com/bbppzh/codex-deepseek-delegate.git
mkdir -p ~/.codex/skills
cp -R codex-deepseek-delegate/skills/deepseek-delegate ~/.codex/skills/deepseek-delegate
chmod +x ~/.codex/skills/deepseek-delegate/scripts/delegate.py
```

Restart Codex App (or open a new thread) so it picks up the new skill.

---

## DeepSeek API Key Setup

Initialize the isolated `~/.codex-deepseek` directory (safe: does not touch `~/.codex`):

```bash
python3 ~/.codex/skills/deepseek-delegate/scripts/delegate.py --init-only
```

Then either export `DEEPSEEK_API_KEY` in your shell or save your key once in the isolated key file:

```bash
umask 077
printf '%s\n' 'sk-your-deepseek-api-key' > ~/.codex-deepseek/.deepseek_api_key
chmod 600 ~/.codex-deepseek/.deepseek_api_key
```

---

## Usage Examples

### Inside Codex App (natural language)

- 「用 `deepseek-delegate` 先幫我掃描這個資料夾的程式結構，列出重點」
- 「把寫這幾個模組的基礎單元測試草稿交給 DeepSeek，寫完你幫我檢查跑過」
- 「讓 `ds` 幫忙把 `logs/` 裡面的報錯整理成一份摘要」

### Standalone CLI

```bash
# Read-only analysis (default)
python3 ~/.codex/skills/deepseek-delegate/scripts/delegate.py \
  --workdir /path/to/repo \
  --json \
  "Summarize the repository layout and list TODO comments."

# Allow editing files in workspace
python3 ~/.codex/skills/deepseek-delegate/scripts/delegate.py \
  --workdir /path/to/repo \
  --sandbox workspace-write \
  --effort high \
  "Add unit tests for utils.py and run pytest."

# Resume an earlier DeepSeek worker thread
python3 ~/.codex/skills/deepseek-delegate/scripts/delegate.py \
  --workdir /path/to/repo \
  --resume <THREAD_ID> \
  "Also document the edge cases in README.md."
```

---

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT
