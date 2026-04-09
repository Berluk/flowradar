---
description: "Use when running terminal commands, writing shell scripts, or executing anything in the JetBrains terminal. Covers heredoc restrictions, frozen terminal recovery, output trimming rules, background process handling, and project command cheatsheet."
---

# FlowRadar — Terminal & Environment Rules

> These rules apply to all AI agent tool calls involving the terminal.
> Violating them causes the JetBrains terminal to freeze silently with no output.

---

## The Core Problem

The JetBrains built-in terminal **freezes silently** when an agent tries to run:

- Heredoc blocks (`<< 'EOF' ... EOF`)
- Multi-line `python -c "..."` commands
- Very long pipe chains

The terminal waits for the block to close and returns nothing.

---

## Mandatory Rules

### ❌ NEVER — heredoc

```bash
# FREEZES terminal — never do this
python3 << 'EOF'
import os
print(os.getcwd())
EOF

cat > file.py << 'EOF'
print("hello")
EOF
```

### ✅ ALWAYS — write files via IDE tools

Use `insert_edit_into_file` or `replace_string_in_file` for all file writes.
Never write files via terminal (no `echo >`, no heredoc, no `python -c "...write..."`).

### ✅ ALWAYS — single-line terminal commands

```bash
# CORRECT — single line, output trimmed
cd /Users/lukasz/flowradar && python -m pytest tests/ -v --tb=short 2>&1 | tail -30

# CORRECT — chained with &&
cd /Users/lukasz/flowradar && source .venv/bin/activate && python lake_integrity.py 2>&1

# WRONG — multi-line python -c
python3 -c "
import polars as pl
print(pl.read_parquet('lake.parquet').shape)
"
```

**Fix for multi-line Python:** write a script file first, then run it:

```bash
# Step 1: insert_edit_into_file → scripts/_tmp_check.py
# Step 2: python -u scripts/_tmp_check.py 2>&1 | tail -20
```

### ✅ ALWAYS — trim long output

Any command that can produce many lines **must** pipe to `| tail -N` or `| head -N`:

```bash
npm run build 2>&1 | tail -20
pytest tests/ -v 2>&1 | tail -40
cat large_file.log | tail -50
```

### ✅ ALWAYS — background flag for servers

Long-running processes must use `isBackground: true`:

```bash
# Correct: isBackground=true → make start
# Wrong: isBackground=false for make start — blocks terminal forever
```

---

## Frozen Terminal Recovery

If terminal stops responding (no output for > 5s):

```bash
osascript -e 'tell application "Terminal" to do script "echo ready"'
```

This opens a new tab in Terminal.app and unblocks the IDE session.

**Verify terminal is alive before complex operations:**

```bash
echo "ping_$(date +%s)"
```

No output in 3s = run recovery above.

---

## File Edit Order

1. **Read** — `read_file` (understand context before editing)
2. **Edit** — `replace_string_in_file` (preferred) or `insert_edit_into_file`
3. **Validate** — `get_errors` (check IDE compiler errors)
4. **Test** — single-line terminal command with `| tail -N`

---

## Project Commands Cheatsheet

| Task              | Command                                                                             |
| ----------------- | ----------------------------------------------------------------------------------- |
| Activate venv     | `source /Users/lukasz/flowradar/.venv/bin/activate`                                 |
| Install deps      | `uv sync --dev`                                                                     |
| Add package       | `uv add <package>`                                                                  |
| Start app         | `make start` (isBackground=true)                                                    |
| Stop app          | `make stop`                                                                         |
| Unit tests        | `python -m pytest tests/main/ tests/legacy/ -v --tb=short 2>&1 \| tail -30`         |
| Integration tests | `python -m pytest tests/integration/ -m integration -v --tb=short 2>&1 \| tail -30` |
| All tests         | `python -m pytest tests/ -v --tb=short 2>&1 \| tail -50`                            |
| Lake integrity    | `python lake_integrity.py 2>&1`                                                     |
| Fix phantom dates | `python scripts/fix_phantom_date.py` (dry-run) / `--apply`                          |
| Sync legacy lake  | `python scripts/sync_legacy_lake.py` (dry-run) / `--apply`                          |
| FE dev server     | `cd frontend && npm run dev` (isBackground=true)                                    |
| FE build          | `cd frontend && npm run build 2>&1 \| tail -20`                                     |

---

## Environment

- **Python:** 3.10.7 via pyenv (`~/.pyenv/versions/3.10.7/`)
- **Venv:** `env/` at repo root — always activate before Python commands
- **Node:** for frontend (`frontend/` dir)
- **Repo root:** `/Users/lukasz/flowradar/`

---

## TL;DR

1. **Files → IDE tools only** — never via terminal
2. **Terminal → single-line commands** + `| tail -N`
3. **Heredoc → NEVER**
4. **Frozen terminal → `osascript` recovery**
5. **Servers → `isBackground: true`**
