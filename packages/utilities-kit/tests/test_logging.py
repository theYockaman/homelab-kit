"""JSON Lines logging."""

import json
from pathlib import Path

from utilities_kit.logging import configure, get_logger


def test_log_line_is_json_with_fields(tmp_path: Path) -> None:
    """Each event is one JSON object carrying its fields."""
    file = tmp_path / "logs" / "app.jsonl"
    configure("INFO", file, root="testapp")
    get_logger("unit", root="testapp").info("thing.done", count=2)
    line = json.loads(file.read_text(encoding="utf-8").strip())
    assert line["event"] == "thing.done"
    assert line["count"] == 2
    assert line["logger"] == "testapp.unit"
    assert line["level"] == "info"
