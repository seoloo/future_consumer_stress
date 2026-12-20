"""장래인구 증감률 표(공개 통계에서 뽑은 CSV)를 읽는 모듈.

표 위치: src/future_stress/ingest/data/future_population_change_rates.csv
만드는 법: extract_population_rates.py (원본은 이 PC의 data/raw, 저장소에는 증감률만 둠)
"""

from pathlib import Path

import pandas as pd

RATES_CSV_PATH = Path(__file__).resolve().parent / "data" / "future_population_change_rates.csv"
TARGET_YEARS = [2030, 2035, 2040]

# 출처 표시. 통계표 이름과 ID, 제공처를 행마다 적어 표만 따로 봐도 어디서 왔는지 알 수 있게 합니다.
SOURCES = {
    "seoul": "KOSIS 국가통계포털, 서울특별시 자치구별 장래인구추계 (orgId=101, tblId=INH_PB0001_2022_11)",
    "gyeonggi": "KOSIS 국가통계포털, 경기도 시군단위 장래인구추계 (orgId=101, tblId=INH_PB0001_2022_31)",
    "busan": "부산광역시 부산통계(data.busan.go.kr), 구군단위 장래인구추계 (2022-2042, 2024-12-24 게시)",
}


def load_rates_table(path=RATES_CSV_PATH):
    """증감률 표를 읽습니다. 열: 출처, 시군구, 연령구간시작, 2030, 2035, 2040 (2026년 대비 %)."""
    return pd.read_csv(path, encoding="utf-8")


def rates_by_region(table, source_key):
    """지역 이름 → {5세 구간 시작 나이: [2030, 2035, 2040 증감률]}"""
    rows = table[table["출처"] == SOURCES[source_key]]
    result = {}
    for region, group in rows.groupby("시군구", sort=False):
        group = group.sort_values("연령구간시작")
        result[region] = {int(s): [float(v) for v in values]
                          for s, values in zip(group["연령구간시작"], group[[str(y) for y in TARGET_YEARS]].to_numpy())}
    return result
