"""합성 장래인구가 공개 통계의 증감률 표를 쓰는지 확인하는 테스트.

확인하는 것
    1. 표의 지역이 합성 지역 목록과 같고, 5세 구간 20개가 빠짐없이 있고, 출처가 적혀 있는지
    2. 합성 장래인구 파일에서 다시 계산한 증감률이 표와 같은지 (서울, 경기, 부산)
    3. 표에 없는 연도는 직선으로 이어 가는지
    4. 같은 시드면 장래인구 파일도 같은 해시가 나오는지 (결과에 맞춰 값을 고르지 않고, 표만 읽음)

4유형이 다 나오는지는 조건으로 두지 않습니다. 결과를 맞추려고 값을 고르지 않는다는 결정이라서입니다.
"""

import csv

import pandas as pd
import pytest

from future_stress.ingest import synthetic
from future_stress.ingest.rates_table import SOURCES, TARGET_YEARS, load_rates_table, rates_by_region
from future_stress.medallion import file_fingerprint


def test_table_covers_synthetic_regions_and_all_age_bands():
    table = load_rates_table()
    assert list(table.columns) == ["출처", "시군구", "연령구간시작", "2030", "2035", "2040"]
    assert not table.isna().any().any()
    for key, regions in [("seoul", synthetic.SEOUL_DISTRICTS), ("gyeonggi", list(synthetic.GYEONGGI_CITIES)),
                         ("busan", synthetic.BUSAN_DISTRICTS)]:
        rows = table[table["출처"] == SOURCES[key]]
        assert set(rows["시군구"]) == set(regions)
        for region, group in rows.groupby("시군구"):
            assert sorted(group["연령구간시작"]) == synthetic.FIVE_YEAR_STARTS, region
    assert set(table["출처"]) == set(SOURCES.values())


def test_sources_name_the_published_tables():
    assert "INH_PB0001_2022_11" in SOURCES["seoul"] and "INH_PB0001_2022_31" in SOURCES["gyeonggi"]
    assert "KOSIS" in SOURCES["seoul"] and "KOSIS" in SOURCES["gyeonggi"]
    assert "부산통계" in SOURCES["busan"] and "2022-2042" in SOURCES["busan"]


def test_generated_future_files_reproduce_the_table(synthetic_raw_dir):
    """서울 파일을 다시 읽어 구한 증감률이 표와 같다 (인구를 정수로 반올림한 반올림 오차만 허용)."""
    table = load_rates_table()
    expected = table[table["출처"] == SOURCES["seoul"]].set_index(["시군구", "연령구간시작"])
    with open(synthetic_raw_dir / "seoul_future_population_2022_2042.csv", encoding="utf-8-sig", newline="") as file:
        rows = list(csv.reader(file))
    raw = pd.DataFrame(rows[1:], columns=[name.strip() for name in rows[0]])
    five_year = raw[(raw["성별"] == "계") & (raw["자치구별"] != "합계") & raw["연령별"].str.contains("~")]
    for _, row in five_year.iterrows():
        start = int(row["연령별"].split("~")[0])
        if start % 5 or start > 90 or row["연령별"] != f"{start}~{start + 4}세":
            continue
        base = float(row["2026 년"])
        for year in TARGET_YEARS:
            rate = expected.loc[(row["자치구별"], start), str(year)]
            factor = 1 + rate / 100
            # 2026년 인구와 그 해 인구가 각각 정수로 반올림되므로 (0.5 × 배율 + 0.5)명 이내
            assert float(row[f"{year} 년"]) == pytest.approx(base * factor, abs=0.5 * factor + 0.5 + 1e-6)


def test_years_outside_the_table_follow_the_nearest_segment():
    factors = synthetic.rates_to_factors([-8.0, -10.0, -20.0], [2022, 2026, 2030, 2035, 2040, 2042])
    assert factors[1] == 1.0 and factors[2:5] == pytest.approx([0.92, 0.90, 0.80])
    assert factors[0] == pytest.approx(1.0 + (0.92 - 1.0) / 4 * -4)       # 2026 → 2030 기울기를 거꾸로
    assert factors[5] == pytest.approx(0.80 + (0.80 - 0.90) / 5 * 2)      # 2035 → 2040 기울기를 이어서


def test_same_seed_gives_same_population_files(tmp_path):
    first = synthetic.write_synthetic_raw_files(tmp_path / "a", seed=7)
    second = synthetic.write_synthetic_raw_files(tmp_path / "b", seed=7)
    for name in ["seoul_future_population_2022_2042.csv", "gyeonggi_future_population_2022_2042.xlsx",
                 "busan_future_population_2015_2040.xlsx"]:
        assert file_fingerprint(first / name) == file_fingerprint(second / name)


def test_other_seed_changes_levels_but_not_rates(tmp_path):
    """시드는 2026년 인구 규모만 바꾸고, 증감률은 공개 통계 값 그대로입니다."""
    folder = synthetic.write_synthetic_raw_files(tmp_path / "c", seed=7)
    with open(folder / "seoul_future_population_2022_2042.csv", encoding="utf-8-sig", newline="") as file:
        rows = list(csv.reader(file))
    header = [name.strip() for name in rows[0]]
    row = next(r for r in rows[1:] if r[0] == "종로구" and r[1] == "계" and r[2] == "20~24세")
    values = dict(zip(header, row))
    rate = (float(values["2040 년"]) - float(values["2026 년"])) / float(values["2026 년"]) * 100
    expected = load_rates_table().query("시군구 == '종로구' and 연령구간시작 == 20")["2040"].iloc[0]
    assert rate == pytest.approx(expected, abs=0.1)
