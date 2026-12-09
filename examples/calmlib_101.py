"""Pick the next task from a synthetic Markdown checklist."""

import asyncio

from calmlib.obsidian.note_parser.models import walk
from calmlib.obsidian.note_parser.parser import parse_items
from calmlib.utils.user_interactions import ask_user_choice

NOTE = """# Release checklist
- [x] Choose a title
- [ ] Draft the release notes
- [ ] Review the demo
"""


async def main() -> None:
    pending = [
        item.content
        for root in parse_items(NOTE)
        for item in walk(root)
        if item.checked is False
    ]
    selection = await ask_user_choice("Choose the next task", pending)
    if selection not in pending:
        raise SystemExit("\nSelect one of the listed tasks.")
    print(f"Next task: {selection}")


if __name__ == "__main__":
    asyncio.run(main())
