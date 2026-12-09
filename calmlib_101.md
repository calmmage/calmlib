# Calmlib 101

Start with local data, then add an input or service integration when the workflow needs it. This example parses a Markdown checklist, offers the unfinished tasks, and prints the selected task.

## Run the example

From the root of this checkout, in a macOS or Linux shell with Python 3.13:

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip --disable-pip-version-check install -q . httpx pydantic-settings PyYAML
.venv/bin/python -m pip check
printf '2\n' | .venv/bin/python examples/calmlib_101.py
```

`pip check` prints `No broken requirements found.` The example prints the following, including the initial blank line. The pipe supplies the answer without echoing it.

```text

Choose the next task
  1) Draft the release notes
  2) Review the demo
Choice: Next task: Review the demo
```

Setup downloads packages from PyPI. The example reads synthetic Markdown and requires no credentials or network access at runtime. The explicit dependencies cover imports used by the current source. Use Python 3.13 for this run. The current LLM wrapper uses Python 3.12 syntax, and the project metadata still lists 3.11.

## What to reach for

| When you need… | Use |
| --- | --- |
| Read an Obsidian-style Markdown checklist | [`parse_items(text)`](calmlib/obsidian/note_parser/parser.py) returns a tree of typed items. Use `walk(item)` to find checkboxes under headings and in nested lists. See the [parser examples and expected results](calmlib/obsidian/note_parser/tests/test_item_types.py). |
| Pause a script for a human decision | Await [`ask_user`, `ask_user_choice`, or `ask_user_confirmation`](calmlib/utils/user_interactions/core.py). The default `input` engine works in a terminal. Call `set_engine(...)` at application startup if you need a different backend. `ask_user_raw` returns the backend’s own response. Validate answers before acting. |
| Ask an LLM for text, a title, or a filled form | [`query_llm_text`](calmlib/llm/litellm_wrapper.py) uses LiteLLM. Pass a Pydantic class as `output_schema` to `query_llm_structured`, or reuse [`generate_title(...).title`](calmlib/llm/utils.py). For a form, give unknown fields nullable defaults and ask for unused paragraph IDs in the same schema. Install `litellm` and configure the selected provider before using hosted models. |
| Inspect local Telegram data | Start with [`tgl status --json`](calmlib/telegram/cli.py), then use the account-specific [archive](calmlib/telegram/archive.py), [folders](calmlib/telegram/folders.py), or [media](calmlib/telegram/media.py) APIs. Status inspects local configuration and storage. Live operations use an authorized [Telethon client](calmlib/telegram/telethon_client.py) for that account. |
| Add logs and report a scheduled job’s result | Use [Loguru via `setup_logger()`](calmlib/logging/mar_2025.py) for logs. Return a [`JobResult`](calmlib/automation.py) from the job and call `send_heartbeat(job_name, result)` when a Healthchecks endpoint is configured. |
| Give a command a dry-run path | [`check_mode()`](calmlib/utils/check_mode/check_mode.py) reads `CHECK_MODE`; branch before the write. `@check_mode(allowed_modes=[...])` checks an instance’s enum mode, as shown in the [mode example](examples/e_misc/check_mode_example.py). |

For exact Markdown structure, start with the parser. For semantic grouping, number the chunks in your application and pass them to `query_llm_structured` with a schema that can refer back to those IDs.

## Follow the walkthrough

Open `docs/try-this/index.html` in your browser from a copy of this checkout. The checklist and video are on the left, with the story of how the example came together on the right. [Agent instructions](docs/try-this/TRY-THIS.md) · [Clean-run evidence](docs/try-this/VERIFICATION.md)
