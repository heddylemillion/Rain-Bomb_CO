"""Write the API's OpenAPI document: `python -m app.scripts.export_openapi [PATH]`.

The frontend's typed client is generated from it (docs/API.md, "Typed client"):

    cd backend && uv run python -m app.scripts.export_openapi ../frontend/lib/openapi.json
    cd frontend && pnpm gen:api

Without PATH the document goes to standard output. The output is stable (sorted keys), so
an unchanged API gives an unchanged file.
"""

import json
import sys
from pathlib import Path

from app.main import app


def render() -> str:
    return json.dumps(app.openapi(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) > 1:
        print("usage: python -m app.scripts.export_openapi [PATH]", file=sys.stderr)
        return 2
    text = render()
    if argv:
        Path(argv[0]).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
