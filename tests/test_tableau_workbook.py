"""Tableau 통합 문서 생성기: XML이 맞는 모양인지, 저장된 .twb가 생성기와 같은지, 경로와 데이터 규칙을 지키는지."""

import re
import xml.etree.ElementTree as ET

import pytest

from future_stress.ops import tableau_workbook as tw


@pytest.fixture(scope="module")
def xml_text():
    return tw.build()


@pytest.fixture(scope="module")
def root(xml_text):
    return ET.fromstring(xml_text.encode("utf-8"))


def test_parses_with_expected_sheets_and_dashboards(root):
    assert len(root.findall("./worksheets/worksheet")) == len(tw.SHEETS)
    assert {d.get("name") for d in root.findall("./dashboards/dashboard")} == set(tw.DASHBOARDS)


def test_saved_workbook_matches_generator(xml_text):
    # 생성기만 고치고 .twb를 다시 만들지 않으면 두 파일이 어긋난다
    assert tw.WORKBOOK_PATH.read_text(encoding="utf-8").replace("\r\n", "\n") == xml_text


def test_every_formula_reference_resolves():
    assert tw.unresolved_references() == []


def test_csv_headers_match_when_csvs_exist():
    data_dir = tw.TABLEAU_DIR / tw.DATA_DIR
    if not any(data_dir.glob("*.csv")):
        pytest.skip("합성 CSV가 없음 (CI). tableau_export --synthetic 뒤에 확인")
    assert tw.check_against_csv(data_dir) == []


def test_reads_only_synthetic_csv_by_relative_path(root, xml_text):
    assert "original" not in xml_text
    dirs = {c.get("directory") for c in root.iter("connection") if c.get("class") == "textscan"}
    assert dirs == {"data/synthetic"}


def test_sheet_fields_are_declared(root):
    # 시트가 쓰는 [원본].[인스턴스]가 그 시트의 datasource-dependencies에 모두 있어야 한다
    for ws in root.findall("./worksheets/worksheet"):
        declared = {ci.get("name") for ci in ws.iter("column-instance")}
        text = ET.tostring(ws, encoding="unicode")
        used = set(re.findall(r"\[federated\.\w+\]\.(\[[a-z]+:[^\]]+:[nqo]k\])", text))
        assert used <= declared, (ws.get("name"), used - declared)


@pytest.mark.parametrize("src", tw.SOURCES, ids=lambda s: s.caption)
def test_tables_in_tableau_order(src):
    # Tableau가 저장하는 순서(사실 표, 그다음 기준 표 이름순)와 다르면
    # "Logical Query missing field" 오류로 열을 엉뚱한 표에서 찾는다
    assert src.tables[1:] == sorted(src.tables[1:])
    assert set(src.links) == set(src.tables[1:])


def test_connection_name_changes_with_content():
    # 연결 이름이 그대로면 Tableau가 예전 열 정보를 캐시에서 다시 쓴다
    before = tw.datasource_xml(tw.WATERFALL)
    tw.TABLE_COLUMNS["change_waterfall"].append(("extra", "string"))
    try:
        after = tw.datasource_xml(tw.WATERFALL)
    finally:
        tw.TABLE_COLUMNS["change_waterfall"].pop()
    name = re.compile(r"textscan\.\w+")
    assert name.search(before).group() != name.search(after).group()


def test_market_colors_cover_mart_market_types():
    # 색 목록의 유형 이름이 dbt mart(gold_market_type)에서 만드는 이름과 같아야 그 유형에 색이 붙는다
    sql = (tw.ROOT / "dbt" / "models" / "gold" / "gold_market_type.sql").read_text(encoding="utf-8")
    case = sql[sql.index("case"):sql.index("as market_type")]
    mart_types = set(re.findall(r"(?:then|else) '([^']+)'", case))
    assert len(mart_types) == 4
    assert set(tw.MARKET_COLORS) == mart_types


def test_dashboard_windows_list_their_sheets(root):
    # 비어 있으면 Tableau Public 앱이 통합 문서를 열지 않는다(2805CF18)
    for dash in root.findall("./dashboards/dashboard"):
        zones = {z.get("name") for z in dash.iter("zone") if z.get("name")}
        window = root.find(f"./windows/window[@class='dashboard'][@name='{dash.get('name')}']")
        points = {v.get("name") for v in window.findall("./viewpoints/viewpoint")}
        assert points == zones, dash.get("name")


def test_worksheet_windows_are_hidden(root):
    windows = root.findall("./windows/window[@class='worksheet']")
    assert len(windows) == len(tw.SHEETS)
    assert all(w.get("hidden") == "true" for w in windows)
