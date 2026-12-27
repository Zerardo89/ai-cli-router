# AI CLI Router 0.5

[Italiano](README.md) | **English**

[![Buy me a coffee](https://img.shields.io/badge/Buy_me_a_coffee-Ko--fi-FF5E5B?style=for-the-badge&logo=ko-fi&logoColor=white)](https://ko-fi.com/zerardo89)

> **Note on language:** Program messages, `brief`/`plan` prompts, and the optional Claude Code rule are currently in Italian only. Task classification recognizes requests in both Italian and English. For full technical details, see the [Italian README](README.md).

## What it is

If you use more than one terminal AI assistant (Claude Code, Codex, Antigravity), you have to decide every time which tool to run, which model to pick, and which effort level to set. Each CLI uses different names and flags.

AI CLI Router is a terminal command that reads your request, chooses the CLI, model, and effort for you, and runs it through the program already installed on your computer. If the first CLI is unavailable or out of quota, it falls back to the next configured one when it is safe to do so.

It is meant for people who have at least one (ideally two or more) of these CLIs installed and work on code projects from the terminal.

What it is **not**:
- it is not an AI model;
- it is not an online service;
- it does not provide free access to models;
- it does not replace subscriptions to the individual CLIs.

## How it works

```text
request -> analysis -> choice -> execution -> response
```

1. **Analysis.** By default, a fast model from a connected CLI classifies the request (first `gemini-helium` via Antigravity, then `claude-haiku-5-5` via Claude Code). If it does not answer, or if you pass `--rules`, local keyword rules decide instead. Classification identifies the task type (read-only, write, review, coordination), complexity (`low`, `medium`, `high`), and whether sensitive topics are involved (security, authentication, passwords, databases, payments, and similar).

2. **Choice.** Based on the classification, the router picks the model tier, effort level, and CLI order:

   | Request type | Model tier | Effort | Default first CLI |
   | --- | --- | --- | --- |
   | simple question | `cheap` | `low` | Claude Code |
   | medium-complexity question | `default` | `medium` | Claude Code |
   | complex question | `capable` | `high` | Claude Code |
   | simple write | `default` | `low` | Antigravity |
   | medium write | `default` | `medium` | Antigravity |
   | complex write or sensitive topics | `capable` | `high` | Antigravity |
   | review | `review` | `medium` or `high` | Antigravity |
   | coordination | `default` or `capable` | `medium` or `high` | Claude Code |

   Fixed rules:
   - 4 or more files passed with `--files` count as complex work (`high`).
   - `xhigh` and `max` are never chosen automatically.
   - CLI order and models per tier can be changed in `~/.ai-router/config.toml`.

   Default models per CLI and tier (from `ai_router/default_config.toml`):

   | CLI | `cheap` | `default` | `capable` | `review` |
   | --- | --- | --- | --- | --- |
   | Claude Code (`claude-code`) | `claude-haiku-5-5` | `sonnet` | `opus` | `opus` |
   | Codex (`codex`) | `gpt-6-luna` | `gpt-6-luna` | `gpt-6-luna` | `gpt-6-luna` |
   | Antigravity (`antigravity`) | `gemini-helium` | `gemini-helium` | `gemini-4-neon` | `gemini-4-neon` |
   | Antigravity, fallback (`antigravity`) | `claude-sonnet-5-5` | `claude-sonnet-5-5` | `claude-opus-5-5` | `claude-opus-5-5` |

3. **Availability.** The router skips CLIs that are disabled, not installed, unable to handle the prompt, or out of quota. Quota can currently be read locally only for Antigravity.

   - When Antigravity's Gemini quota is exhausted, the router uses the Claude models included in the Antigravity subscription (separate "Claude and GPT models" quota), before falling back to Claude Code.
   - If that quota is exhausted too, it moves on to the next CLI.
   - Quality never changes: the model tier and effort stay what the rules decided; Antigravity's quota only decides who runs the task. Above 10% quota Antigravity runs everything. Between 10% and 5% it accepts only simple tasks (cheap models such as `gemini-helium` with `low` or `medium` effort); tasks needing a high-performance model (`neon`, `claude-opus`) or `high`/`xhigh`/`max` effort go to Antigravity's Claude fallback or the next CLI, with the same tier and effort. At 5% or less the quota is exhausted for every task. This applies to both Antigravity quota groups (Gemini and Claude/GPT fallback). Claude Code and Codex do not expose quota locally, so thresholds do not apply to them. The routing reason names the threshold (e.g. "quota below the 10% threshold for gemini-4-neon/high").
   - Thresholds are set in `[clis.antigravity.quota_thresholds]` of `~/.ai-router/config.toml`. Keys: `<family>`, `<family>+<effort>`, `"*+<effort>"`. Precedence: family+effort > family > `*+effort` > `min_quota_fraction` (default `0.05`); a threshold never goes below `min_quota_fraction`. Families are model names without version (`neon`, `helium`, `claude-opus`, `claude-sonnet`), so rules also cover new versions. Defaults: `neon = 0.10`, `claude-opus = 0.10`, `"*+high"`/`"*+xhigh"`/`"*+max"` = `0.10`. Example: `"neon+high" = 0.15`. See the Italian README for full detail.
   - Fallback models missing from `agy models` are skipped; `xhigh` and `max` become `high` on Claude models.
   - To disable a tier: `cheap_fallback_model = ""` (or the key for that tier) under `[clis.antigravity]` in `~/.ai-router/config.toml`.

4. **Execution.** It runs the chosen CLI inside the project folder, in read-only or write mode depending on the task, and streams the response as it arrives.

5. **Fallback.** If a CLI fails, the router moves to the next one only when it is safe. For write tasks, fallback happens only on recognized errors for unavailable models, authentication, or quota, so two CLIs do not edit the same files. It never falls back after a timeout or Ctrl+C.

Real example:

```powershell
ai-router route "Fix the password check in login" --write --files 2
```

Even with only 2 files, the request is forced into write mode (`--write`) and concerns a sensitive topic (the password). The router classifies it as critical, picks the `capable` tier with `high` effort, and selects Antigravity as the first CLI (followed by Claude Code and Codex if unavailable). `route` does not run the task or modify files, but the initial classification may call a fast model and use a small amount of quota (with `--rules`, classification stays local).

## From idea to plan

When you want to turn a rough idea into concrete steps before writing code, you can run each stage separately:

```text
brief (questions) -> answers -> plan (spec and steps) -> run (one step at a time)
```

- `brief` reviews the idea and prepares targeted questions without modifying project files.
- You answer the questions (manually or in a JSON file passed with `--answers`).
- `plan` uses the idea and answers to write a specification and a step-by-step plan, always in read-only mode.
- `run` executes one step at a time.

The router never runs an entire plan on its own: you run each step manually, or Claude Code does so if you enable the optional rule.

## Connection, data, and security

- Uses the CLIs already installed on your computer with the login you already completed.
- Never asks for or stores passwords, tokens, or API keys: when authentication is needed, it opens the CLI's official login flow.
- Prompts are sent to the providers of the CLIs you use, including during the initial classification step. With `--rules`, classification stays local, but execution still calls the chosen CLI and consumes your subscription quota.
- Do not put secrets (passwords, keys, tokens) in prompts.
- By default, the local log (`~/.ai-router/logs/decisions.jsonl`) stores only the prompt length, not the prompt text.
- Does not pass flags that bypass CLI permissions.

## Requirements

- **Operating system**: Windows (macOS and Linux have not been tested yet).
- **Python 3.11 or newer**: https://www.python.org/downloads/windows/ (check *Add python.exe to PATH* during setup).
- **At least one supported AI CLI installed**:
  - **Claude Code** (`claude`): https://code.claude.com/docs/en/setup
  - **Codex** (`codex`): https://github.com/openai/codex
  - **Antigravity** (`agy`): https://antigravity.google/download

## Installation

### Quick method (double-click)

1. Download the project as a ZIP from GitHub (**Code > Download ZIP**).
2. Extract the folder on your computer.
3. Double-click `installa.cmd`: it installs `ai-router` and immediately starts the guided setup to choose which CLIs to connect.

### Terminal alternative

Open PowerShell or Command Prompt in the extracted folder and run:

```powershell
python -m pip install .
ai-router setup
```

For non-interactive use (for example in a script), pass the CLIs to enable directly:

```powershell
ai-router setup --clis claude-code,antigravity
```

## Guided setup example

The program currently prints its prompts and summary in Italian. Below is a typical `ai-router setup` session followed by an English translation:

```text
Configurazione guidata di ai-router
Usa le CLI già installate sul PC con i tuoi account: non chiede né salva password o chiavi.

CLI rilevate:
- Claude Code (claude-code): installata (2.1.300)
- Codex (codex): non installata — https://github.com/openai/codex
- Antigravity (antigravity): installata (1.5.30)

Le CLI non installate restano disattivate. Rilancia 'ai-router setup' dopo averle installate.
Vuoi collegare Claude Code? [S/n] s
Vuoi collegare Antigravity? [S/n] s
Configurazione salvata in C:\Users\tuo-utente\.ai-router\config.toml.
Provo se rispondono? Usa una piccola parte della quota. [S/n] s
Prova di Claude Code...
  Claude Code: OK
Prova di Antigravity...
  Antigravity: OK

Riepilogo configurazione:
- Collegate e funzionanti: Claude Code (claude-code), Antigravity (antigravity)
- Collegate ma non verificate/non funzionanti: nessuna
- Non collegate: Codex (codex)

Prova: ai-router run "Spiega cosa fa questo progetto" --read-only
```

Translation: the wizard lists detected CLIs and versions, leaves uninstalled ones disabled, asks whether to connect each installed CLI (`S/n` = `Y/n`), saves `~/.ai-router/config.toml`, optionally sends a short test prompt (using a small amount of quota), prints a summary of connected/unverified/disconnected CLIs, and suggests a first read-only command.

## First commands

```powershell
# Check connected CLIs, versions, and quota status
ai-router status

# Preview which CLI and model would be chosen without running the task (initial analysis may use quota; with --rules it stays local)
ai-router route "Explain what this project does" --read-only

# Run your first read-only request
ai-router run "Explain what this project does" --read-only

# Like brief and plan, route and run accept '-' to read the request from stdin in UTF-8 (handy for long text or quotes)
# ($OutputEncoding is needed because Windows PowerShell 5.1 otherwise pipes ASCII and accented characters become '?')
$OutputEncoding = [System.Text.Encoding]::UTF8
Get-Content request.txt -Raw | ai-router run - --read-only

# Review an idea and prepare questions before writing code
ai-router brief "I want an app to track daily expenses"
```

## Changing your mind after installation

You can change which CLIs are enabled at any time:

```powershell
# Re-run the guided setup (defaults reflect your current choices)
ai-router setup

# Enable or disable a single CLI directly
ai-router enable codex
ai-router disable codex
```

## Automatic use with Claude Code (optional)

Without any extra rule, you run `ai-router` manually from the terminal. If you use Claude Code and want Claude to invoke `ai-router` on its own (to ask clarifying questions, prepare plans, and delegate coding steps to the connected CLIs), you can add the ready-made rule:

1. Open [docs/regola-claude.md](docs/regola-claude.md) (in Italian) and copy its full contents.
2. Paste it at the bottom of `C:\Users\<your-user>\.claude\CLAUDE.md` to apply it to all projects (create the file if missing), or into a single project's `CLAUDE.md`.
3. Start a new Claude Code session.

The first time, Claude may ask permission to run `ai-router`. To remove it later, simply delete that text from `CLAUDE.md`.

Each step consumes quota from the connected CLIs, and CLIs directly edit project files: use `git` so you can always review changes and roll them back.

## Common issues

- **Windows SmartScreen warning when double-clicking `installa.cmd`**: Windows may warn because the file was downloaded from the internet and is not digitally signed. Right-click `installa.cmd` and open it in Notepad to inspect it; if you trust it, choose **More info** > **Run anyway**, or use the terminal commands (`python -m pip install .` and `ai-router setup`).
- **CLI not found**: install the CLI from the link in *Requirements*, open a new terminal so `PATH` updates, and run `ai-router setup` again.
- **Expired login**: run the CLI's official login command again (`claude auth login`, `codex login`, or `agy login`), or re-run `ai-router setup`.
- **`ai-router` command not found**: close and reopen your terminal; if needed, replace `ai-router` with `py -3 -m ai_router.cli` (or `python -m ai_router.cli`).
- **Quota exhausted**: check with `ai-router status`. If multiple CLIs are connected, the router falls back to another available CLI; otherwise wait for the quota to reset or connect another CLI with `ai-router setup`.

## Uninstall

To remove the command, run:

```powershell
python -m pip uninstall ai-router
```

To also remove saved settings, model cache, and logs, delete the `.ai-router` folder inside your user directory (on Windows, `C:\Users\<your-user>\.ai-router`).

## Configuration (summary)

Configuration is looked up in this order:

1. `--config <path>`
2. environment variable `AI_ROUTER_CONFIG`
3. `~/.ai-router/config.toml`
4. package defaults (`ai_router/default_config.toml`)

The current working directory is never searched, to avoid untrusted local configs. Your user file is merged per section and field with the package defaults, so it only needs to contain overrides.

Main sections: `[general]`, `[classifier]`, `[routing]`, `[models]`, `[planning]`, and `[clis.<name>]`. You can inspect and manage models with `ai-router models`, `ai-router models refresh`, `ai-router models set <cli> <role> <model>` (for example `ai-router models set antigravity capable-fallback claude-opus-5-5`), and `ai-router models ack <family>`. Fallback models also follow automatic updates to the latest version in the same family and appear on the `Riserva:` line in `ai-router models`. See the [Italian README](README.md#configurazione) for every key and default value.

## Decision log

Every decision (`route`, `run`, `brief`, and `plan`, unless `--no-log` is passed) is appended as JSONL to `~/.ai-router/logs/decisions.jsonl`. With `log_prompt = false` (default), only `prompt_length` is saved. With `log_prompt = true`, a truncated `prompt_preview` is saved after redacting tokens, JWTs, keys, URLs with passwords, and `PRIVATE KEY` blocks. Write errors print a warning on `stderr` without stopping the command.

## Adding a new CLI

The router (`ai_router/router.py`) is decoupled from concrete CLIs via `AdapterRegistry` (`ai_router/registry.py`):

1. Create an adapter in `ai_router/adapters/<new_cli>.py` inheriting from `CliAdapter` (`ai_router/adapters/base.py`) and implementing `build_command(...) -> Invocation`.
2. Register its factory in `DEFAULT_ADAPTER_FACTORIES` inside `ai_router/registry.py`.
3. Add `[clis.<new_cli>]` in `ai_router/default_config.toml` (or in `~/.ai-router/config.toml`).

## Development

Requires Python `>= 3.11`. No external runtime dependencies.

```powershell
python -m pip install -e ".[dev]"
pytest
pytest -m live
ruff check .
mypy --strict ai_router tests
```

## License

This project is distributed under the MIT License. See [LICENSE](LICENSE) for the full text.

## Support the project

AI CLI Router is free. If you find it useful, you can [buy me a coffee on Ko-fi](https://ko-fi.com/zerardo89). ☕
