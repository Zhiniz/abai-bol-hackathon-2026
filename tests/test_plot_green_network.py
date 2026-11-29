"""Тесты картинки: категории пятен и сохранение PNG."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import plot_green_network as plot  # noqa: E402
import probe_green_network as base  # noqa: E402
from test_probe_bridges import bridge_payload  # noqa: E402

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def test_classify_marks_main_other_and_isolated():
    assert plot.classify([0, 0, 0, 1, 1, 2]) == ["main", "main", "main", "other", "other", "isolated"]


def test_classify_prefers_lower_label_when_groups_are_equal():
    assert plot.classify([1, 1, 0, 0]) == ["other", "other", "main", "main"]


def test_plural_agrees_with_the_number():
    forms = {count: plot.plural(count) for count in (1, 2, 5, 11, 21, 68, 112, 1803, 2592)}
    assert forms == {
        1: "пятно", 2: "пятна", 5: "пятен", 11: "пятен", 21: "пятно",
        68: "пятен", 112: "пятен", 1803: "пятна", 2592: "пятна",
    }


def test_main_writes_a_png(tmp_path, monkeypatch, capsys):
    out = tmp_path / "media" / "map.png"
    monkeypatch.setattr(base, "fetch_overpass", lambda *a, **k: bridge_payload())
    assert plot.main(["--cache-dir", str(tmp_path), "--out", str(out)]) == 0
    assert out.read_bytes().startswith(PNG_SIGNATURE)
    assert out.stat().st_size > 10_000
    assert str(out) in capsys.readouterr().out


def test_main_returns_error_code_when_data_unavailable(tmp_path, monkeypatch, capsys):
    def unavailable(*args, **kwargs):
        raise RuntimeError("Overpass недоступен")

    monkeypatch.setattr(base, "fetch_overpass", unavailable)
    assert plot.main(["--cache-dir", str(tmp_path), "--out", str(tmp_path / "map.png")]) == 1
    assert "Overpass недоступен" in capsys.readouterr().err
