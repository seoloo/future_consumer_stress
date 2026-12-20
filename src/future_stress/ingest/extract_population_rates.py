"""장래인구 증감률 표 뽑기 (합성 데이터 생성기가 읽는 공개 통계 표).

왜 필요한가요?
    합성 데이터의 장래인구 증감 방향을 직접 지어내면 모든 지역이 같은 방향이 되어,
    결과(착시성장 100%, 지속성장형 0곳)에 맞춰 값을 고른 것처럼 보일 수 있습니다.
    그래서 공개 통계(KOSIS 장래인구추계)에서 지역별, 5세 구간별 증감률만 뽑아 저장소에 두고,
    합성 생성기가 이 표를 읽습니다. 결제 데이터는 계속 지어낸 값입니다.

무엇을 뽑나요?
    서울 자치구 25곳, 경기 시군 31곳, 부산 구군 16곳 × 5세 구간 20개 (0~4세 ... 90~94세, 95세 이상)의
    2026년 대비 2030, 2035, 2040년 증감률(%). 인구 수는 저장하지 않고 증감률만 저장합니다.
    원본 파일은 이 PC의 data/raw/ 아래에 있고 저장소에 올리지 않습니다.
    부산은 부산통계 '구군단위 장래인구추계 (2022-2042)'를 내려받은 파일을 씁니다. 공모전 때 쓴
    busan_future_population_2015_2040.xlsx는 어느 게시물 파일인지 확인하지 못해(docs/data_sources.md) 쓰지 않습니다.

기존 처리와 맞춘 점
    - 연령 구간은 population.py와 같은 5세 구간입니다. 서울 90세 이상 누락(공모전 결과표 재현용)은
      진단 파이프라인이 파일을 읽을 때 일어나는 일이라, 이 표에는 90~94세, 95세 이상도 그대로 담습니다.
    - 서울은 5세 구간 행의 '계'(남녀 합), 경기, 부산은 연령별(2)가 '소계'인 행만 씁니다 (1세 행, 합계 행은 중복 집계).

실행 방법 (저장소 루트에서)
    .venv\\Scripts\\python -m future_stress.ingest.extract_population_rates
    .venv\\Scripts\\python -m future_stress.ingest.extract_population_rates --raw-dir <data/raw 위치>
"""

import argparse
import csv
import re

import pandas as pd

from .. import config
from .rates_table import RATES_CSV_PATH, SOURCES, TARGET_YEARS

SEOUL_FILE = "seoul_future_population_2022_2042.csv"
GYEONGGI_FILE = "gyeonggi_future_population_2022_2042.xlsx"
BUSAN_FILE = "busan_future_population_2022_2042.xlsx"   # 부산통계에서 따로 내려받은 파일 (공모전 때 쓴 2015_2040 파일과 다름)


def band_start(label):
    """'0~4세', '0 - 4세', '95세 이상' → 구간 시작 나이. 1세 행('0세')과 합계 행은 None."""
    text = str(label).replace(" ", "")
    if text.endswith("세이상"):
        return int(text[:-3])
    match = re.fullmatch(r"(\d+)[~-](\d+)세", text)
    return int(match.group(1)) if match else None


def _to_rates(table, region_column, source_key):
    """구간 × 연도 인구 표 → 2026년 대비 증감률(%) 표."""
    base_year = config.POPULATION_BASE_YEAR
    result = table[[region_column, "시작나이"]].copy()
    result.columns = ["시군구", "연령구간시작"]
    for year in TARGET_YEARS:
        result[f"{year}"] = ((table[year] - table[base_year]) / table[base_year] * 100).round(4)
    result.insert(0, "출처", SOURCES[source_key])
    return result


def seoul_rates(path):
    with open(path, "r", encoding="utf-8-sig", newline="") as file:
        rows = list(csv.reader(file))
    raw = pd.DataFrame(rows[1:], columns=[name.strip() for name in rows[0]])
    raw = raw[(raw["성별"] == "계") & (raw["자치구별"] != "합계")].copy()
    raw["시작나이"] = raw["연령별"].map(band_start)
    raw = raw[raw["시작나이"].notna() & raw["연령별"].str.contains("~|이상")].copy()
    for year in [config.POPULATION_BASE_YEAR] + TARGET_YEARS:
        raw[year] = pd.to_numeric(raw[f"{year} 년"])
    return _to_rates(raw, "자치구별", "seoul")


def kosis_format_rates(path, province_total_name, source_key):
    """경기, 부산처럼 시군구, 성별이 병합 셀인 엑셀 형식."""
    raw = pd.read_excel(path, sheet_name=0, header=0)
    raw["시군구별"] = raw["시군구별"].ffill()
    raw["성별"] = raw["성별"].ffill()
    raw = raw[(raw["성별"] == "계") & (raw["연령별(2)"] == "소계") & (raw["시군구별"] != province_total_name)].copy()
    raw["시작나이"] = raw["연령별(1)"].map(band_start)
    raw = raw[raw["시작나이"].notna()].copy()
    return _to_rates(raw, "시군구별", source_key)


def build_rates_table(raw_dir):
    table = pd.concat([seoul_rates(raw_dir / SEOUL_FILE),
                       kosis_format_rates(raw_dir / GYEONGGI_FILE, "경기도", "gyeonggi"),
                       kosis_format_rates(raw_dir / BUSAN_FILE, "부산광역시", "busan")], ignore_index=True)
    return table.astype({"연령구간시작": int})


def main():
    parser = argparse.ArgumentParser(description="공개 장래인구에서 증감률 표 뽑기")
    parser.add_argument("--raw-dir", default=config.RAW_DATA_DIR, help="원본 폴더 (기본: data/raw)")
    arguments = parser.parse_args()
    from pathlib import Path
    table = build_rates_table(Path(arguments.raw_dir))
    table.to_csv(RATES_CSV_PATH, index=False, encoding="utf-8", lineterminator="\n")
    print(f"{len(table)}행을 {RATES_CSV_PATH}에 저장했습니다 ({table['시군구'].nunique()}개 지역).")


if __name__ == "__main__":
    main()
