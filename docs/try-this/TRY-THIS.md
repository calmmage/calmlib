# Calmlib 101 · Pick the next task

Turn a Markdown checklist into a terminal prompt with Calmlib. You’ll need Git, Python 3.13 with venv and pip, and a macOS or Linux shell. Setup downloads the dependencies. The demo itself runs locally with no account or API key.

[Open the runnable repo](https://github.com/calmmage/calmlib/pull/15)
[Video](walkthrough.mp4)

Start in a folder where you can create a new checkout. Use the same terminal for all four steps and tick each box when you see its expected result.

## 1. Check out the guide

Clone the public repo and switch to the exact draft PR ref. If you already opened this guide from that checkout, start at step 2.

```sh
git clone -q https://github.com/calmmage/calmlib.git
cd calmlib
git fetch -q origin refs/pull/15/head
git switch -q --detach FETCH_HEAD
ls examples/calmlib_101.py
```

**Expected result** — The terminal lists examples/calmlib_101.py.

## 2. Install in a fresh environment

Run these commands from the calmlib checkout. Keep using the Python inside .venv for the rest of the walkthrough.

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip --disable-pip-version-check install -q . httpx pydantic-settings PyYAML
.venv/bin/python -m pip check
```

**Expected result** — The final line reads “No broken requirements found.”

## 3. Select the second open task

Run the example with 2 piped to the prompt. The script parses a built-in Markdown checklist and offers its two unchecked items.

```sh
printf '2\n' | .venv/bin/python examples/calmlib_101.py
```

**Expected result** — The menu lists Draft the release notes and Review the demo. The last line is “Choice: Next task: Review the demo”.

## 4. Change the answer

Run the same script with 1. The Markdown and code stay the same.

```sh
printf '1\n' | .venv/bin/python examples/calmlib_101.py
```

**Expected result** — The same two tasks appear. The last line is “Choice: Next task: Draft the release notes”.

## From a library rework to one working example

On July 6, Petr put a 101 guide on the list for a Calmlib rework. By July 24, he wanted a brief reference for the tools he would reach for again. The guide starts with the current public checkout so the names, signatures, and examples can be checked against the code readers will run.

The first import probe hit a missing httpx dependency. The current source also uses Python 3.12 syntax in its LLM wrapper. The setup uses Python 3.13 and names the imports the example needs, so it works from a fresh environment with no existing project packages.

Petr’s notes called out both text structure and user callbacks. The first example only inspected the parser’s top-level items and found no tasks under the heading. Walking the tree revealed the checkboxes. The script passes the unchecked items to Calmlib’s terminal input engine and validates the selection before printing it.

The alternate input changes which task is printed. An unlisted choice exits with an error. The reference also points to the LiteLLM and Pydantic helpers Petr called out for titles and forms, alongside the local Telegram and logging APIs. This run exercises the Markdown and input APIs with synthetic data.
