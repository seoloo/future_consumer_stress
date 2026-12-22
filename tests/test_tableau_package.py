"""Tableau Public용 .twbx 패키지: 합성 CSV와 .twb만 묶고, 원본 폴더는 넣지 않는다."""

import zipfile

import pytest

from future_stress.ops import tableau_package as tp
from future_stress.ops import tableau_workbook as tw


def _fake_tableau_dir(tmp_path, data_dir=tw.DATA_DIR):
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / tw.WORKBOOK_PATH.name).write_text(tw.build(), encoding="utf-8")
    folder = tmp_path / data_dir
    folder.mkdir(parents=True)
    for table, columns in tw.TABLE_COLUMNS.items():
        (folder / f"{table}.csv").write_text(",".join(c for c, _ in columns) + "\n", encoding="utf-8")
    return tmp_path


def test_package_holds_workbook_and_synthetic_csv_only(tmp_path):
    out = tp.build_package(tmp_path / "out" / "w.twbx", _fake_tableau_dir(tmp_path / "t"))
    with zipfile.ZipFile(out) as z:
        names = z.namelist()
    assert names[0] == tw.WORKBOOK_PATH.name
    assert sorted(names[1:]) == sorted(f"{tw.DATA_DIR}/{t}.csv" for t in tw.TABLE_COLUMNS)
    assert not any("original" in n for n in names)
    assert not out.with_suffix(".twbx.tmp").exists()


def test_missing_csv_is_refused(tmp_path):
    tableau_dir = _fake_tableau_dir(tmp_path)
    (tableau_dir / tw.DATA_DIR / "dim_month.csv").unlink()
    with pytest.raises(ValueError, match="dim_month"):
        tp.package_members(tableau_dir)


def test_csv_header_mismatch_is_refused(tmp_path):
    tableau_dir = _fake_tableau_dir(tmp_path)
    (tableau_dir / tw.DATA_DIR / "dim_month.csv").write_text("wrong,header\n", encoding="utf-8")
    with pytest.raises(ValueError, match="머리글"):
        tp.package_members(tableau_dir)


def test_workbook_pointing_at_original_data_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(tw, "DATA_DIR", "data/original")
    with pytest.raises(ValueError, match="원본"):
        tp.package_members(_fake_tableau_dir(tmp_path, "data/original"))


def test_original_word_inside_workbook_is_refused(tmp_path):
    tableau_dir = _fake_tableau_dir(tmp_path)
    path = tableau_dir / tw.WORKBOOK_PATH.name
    path.write_text(path.read_text(encoding="utf-8") + "<!-- data/original -->", encoding="utf-8")
    with pytest.raises(ValueError, match="원본"):
        tp.package_members(tableau_dir)
