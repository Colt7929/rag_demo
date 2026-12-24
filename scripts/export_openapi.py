"""Export FastAPI OpenAPI schema offline (no PG or GPU required)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.api.app import create_app


def main() -> None:
    app = create_app(init_on_startup=False)
    schema = app.openapi()
    out_path = ROOT / "docs" / "openapi.json"
    out_path.write_text(
        json.dumps(schema, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Exported OpenAPI schema to {out_path} ({len(schema.get('paths', {}))} paths)")


if __name__ == "__main__":
    main()
