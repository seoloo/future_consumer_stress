"""SQL 분석 쿼리 모음(dbt/analyses/)이 정답지와 같은 숫자를 내는지. (기록: docs/notes/29_sql_analyses.md)

dbt compile이 만든 SQL(dbt/target/compiled/.../analyses/)을 읽기 전용 계정 bi_reader로 합성 mart에서 돌려
mart_kpi_monthly(KPI 정답지), 변화 분해 파이썬 결과, gold_market_type_counts와 맞춰 봅니다.
컴파일 결과나 DB가 없으면 통합 테스트는 건너뜁니다. CI는 dbt build, dbt compile 뒤에 이 파일만 따로 다시 돌립니다.
"""

import re
import secrets
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from future_stress import config
from future_stress.analysis import change_decomposition as cd
from future_stress.io_utils import read_env_value
from future_stress.ops import tableau_export
from future_stress.storage.warehouse import Warehouse

ANALYSES_DIR = config.PROJECT_ROOT / "dbt" / "analyses"
COMPILED_DIR = config.PROJECT_ROOT / "dbt" / "target" / "compiled" / "future_stress" / "analyses"
MART_SCHEMA = "synthetic_mart"
GOLD_SCHEMA = "synthetic_gold"
REL_TOL = 1e-9


# ===========================================================================
# 소스 파일 점검 (DB 없이)
# ===========================================================================

def source_files():
    return sorted(ANALYSES_DIR.glob("*.sql"))


def test_every_query_has_header_and_uses_ref_only():
    files = source_files()
    assert len(files) >= 6
    for path in files:
        text = path.read_text(encoding="utf-8")
        header = re.match(r"\s*\{#(.*?)#\}", text, re.S)
        assert header, f"{path.name}: 머리말 주석이 없음"
        for label in ("묻는 것:", "쓰는 표:", "정답지:"):
            assert label in header.group(1), f"{path.name}: 머리말에 '{label}'가 없음"
        body = text[header.end():]
        assert "{{ ref(" in body, f"{path.name}: ref()로 표를 부르지 않음"
        # 스키마 이름을 직접 쓰면 원본 mart와 합성 synthetic_mart를 dbt가 고를 수 없음
        assert not re.search(r"\b(synthetic_)?(mart|gold|silver|raw)\.\w", body), f"{path.name}: 스키마를 직접 씀"


# ===========================================================================
# 실행 도우미
# ===========================================================================

def compiled_sql(name):
    path = COMPILED_DIR / f"{name}.sql"
    if not path.exists():
        pytest.skip(f"컴파일된 SQL이 없음 (dbt compile 전): {path.name}")
    return path.read_text(encoding="utf-8")


def run(warehouse, query):
    with warehouse.connect() as connection:
        connection.read_only = True
        cursor = connection.execute(query)
        columns = [column.name for column in cursor.description]
        frame = pd.DataFrame(cursor.fetchall(), columns=columns)
    return frame


def to_float(frame, columns):
    frame = frame.copy()
    for column in columns:
        frame[column] = pd.to_numeric(frame[column], errors="coerce").astype(float)
    return frame


def assert_same(actual, expected, keys, columns):
    """두 표의 줄(keys)이 같고, 값(columns)은 오차 안에서 같음. 둘 다 비어 있는 값(NaN)은 같은 값으로 봄."""
    actual = to_float(actual[[*keys, *columns]], columns).sort_values(keys, ignore_index=True)
    expected = to_float(expected[[*keys, *columns]], columns).sort_values(keys, ignore_index=True)
    assert len(actual) == len(expected), f"줄 수가 다름: {len(actual)} ≠ {len(expected)}"
    assert actual[keys].equals(expected[keys]), "줄(키)이 다름"
    for column in columns:
        assert np.allclose(actual[column], expected[column], rtol=REL_TOL, atol=1e-9, equal_nan=True), \
            f"{column} 값이 정답지와 다름"
        assert (actual[column].isna() == expected[column].isna()).all(), f"{column}의 빈 값 위치가 다름"


@pytest.fixture(scope="module")
def reader():
    """읽기 전용 계정으로 합성 mart를 읽음. 없으면 건너뜀."""
    try:
        user, password = read_env_value("BI_READER_USER"), read_env_value("BI_READER_PASSWORD")
        warehouse = Warehouse.from_environment(user=user, password=password)
        with warehouse.connect() as connection:
            if connection.execute(f"SELECT to_regclass('{MART_SCHEMA}.mart_kpi_monthly')").fetchone()[0] is None:
                pytest.skip("synthetic_mart가 없음 (합성 dbt build 전)")
    except pytest.skip.Exception:
        raise
    except Exception as error:  # noqa: BLE001
        pytest.skip(f"읽기 계정으로 PostgreSQL에 연결할 수 없음: {type(error).__name__}")
    return warehouse


@pytest.fixture(scope="module")
def kpi(reader):
    return run(reader, f"SELECT * FROM {MART_SCHEMA}.mart_kpi_monthly")


# ===========================================================================
# 합성 mart의 정답지와 맞춰 보기
# ===========================================================================

KEYS = ["base_month", "province"]


@pytest.mark.integration
def test_monthly_change_matches_kpi(reader, kpi):
    result = run(reader, compiled_sql("01_monthly_change_lag"))
    assert_same(result, kpi, KEYS, ["amount", "amount_change_vs_prev_month"])
    assert kpi["amount_change_vs_prev_month"].isna().any()            # 첫 달은 비어 있음


@pytest.mark.integration
def test_amount_per_payment_matches_kpi(reader, kpi):
    result = run(reader, compiled_sql("02_amount_per_payment"))
    assert_same(result, kpi, KEYS, ["amount", "payment_count", "amount_per_payment"])
    # 칸별 건당 금액의 평균은 정답과 다른 값이어야 함 (정의가 다름을 쿼리가 보여 줌)
    merged = to_float(result, ["amount_per_payment", "avg_of_cell_ratios"])
    assert not np.allclose(merged["amount_per_payment"], merged["avg_of_cell_ratios"], rtol=1e-6)


@pytest.mark.integration
def test_age_60_plus_share_matches_kpi(reader, kpi):
    result = run(reader, compiled_sql("03_age_structure"))
    per_month = result.drop_duplicates(KEYS)
    assert_same(per_month, kpi, KEYS, ["age_60_plus_amount_share"])
    shares = to_float(result, ["age_amount_share"]).groupby(KEYS)["age_amount_share"].sum()
    assert np.allclose(shares, 100)                                     # 연령대 몫을 모두 더하면 100%


@pytest.mark.integration
def test_change_decomposition_matches_python(reader, kpi):
    result = run(reader, compiled_sql("04_change_decomposition"))
    frames = tableau_export.read_mart(reader.connect, MART_SCHEMA,
                                      tables=["fct_card_spending_monthly", "dim_region", "dim_industry"])
    expected = cd.volume_price(cd.spending_table(frames), ["province"])
    assert_same(result, expected, KEYS, ["change", "count_effect", "price_effect"])
    # 두 효과의 합 = 변화, 변화 = 정답지의 (이번 달 − 지난달)
    both = to_float(result, ["change", "count_effect", "price_effect"])
    assert np.allclose(both["count_effect"] + both["price_effect"], both["change"], rtol=REL_TOL, atol=0.01)
    answer = to_float(kpi, ["amount", "prev_month_amount"]).dropna(subset=["prev_month_amount"])
    answer = answer.assign(change=answer["amount"] - answer["prev_month_amount"])
    assert_same(result, answer, KEYS, ["change"])


@pytest.mark.integration
def test_market_type_counts_match_gold_and_diagnosis(reader):
    result = run(reader, compiled_sql("05_market_type_counts"))
    owner = Warehouse.from_environment()                               # Gold는 읽기 계정이 못 읽으므로 파이프라인 계정
    try:
        gold = run(owner, f"SELECT * FROM {GOLD_SCHEMA}.gold_market_type_counts")
    except Exception as error:  # noqa: BLE001
        pytest.skip(f"합성 gold를 읽을 수 없음: {type(error).__name__}")
    gold = gold[gold[["seoul", "busan", "gyeonggi"]].sum(axis=1) > 0]       # 한 곳도 없는 유형은 SQL에 줄이 없음
    assert_same(result, gold, ["market_type"], ["seoul", "busan", "gyeonggi"])
    diagnosis = run(reader, f"SELECT count(*) AS n FROM {MART_SCHEMA}.fct_market_diagnosis WHERE is_analysis_target")
    assert int(to_float(result, ["total"])["total"].sum()) == int(diagnosis["n"][0])


@pytest.mark.integration
def test_top_industries_are_ranked_and_limited(reader):
    result = to_float(run(reader, compiled_sql("06_top_industries_by_province")), ["amount", "rank_in_province"])
    assert len(result) > 0
    for province, one in result.groupby("province"):
        assert list(one["rank_in_province"]) == list(range(1, len(one) + 1)), province
        assert len(one) <= 3
        assert (one["amount"].diff().dropna() <= 0).all(), f"{province}: 금액이 내림차순이 아님"


# ===========================================================================
# 빠진 달, 해가 바뀌는 달 (합성 데이터에는 빠진 달이 없어서 작은 표를 직접 만들어 확인)
# ===========================================================================

# (달, 지역, 연령대, 이용금액, 건수). 서울은 2026-02가 빠졌고 해가 바뀌며, 부산은 빠진 달이 없음.
SMALL_ROWS = [
    (202512, "서울특별시 종로구", "20대", 1000, 10), (202512, "서울특별시 종로구", "60대이상", 1000, 10),
    (202601, "서울특별시 종로구", "20대", 1000, 10), (202601, "서울특별시 종로구", "60대이상", 1200, 10),
    (202603, "서울특별시 종로구", "20대", 1200, 10), (202603, "서울특별시 종로구", "60대이상", 1440, 10),
    (202512, "부산광역시 중구", "20대", 500, 5),
    (202601, "부산광역시 중구", "20대", 400, 8),
    (202602, "부산광역시 중구", "20대", 440, 4),
]


@pytest.fixture(scope="module")
def small():
    """작은 표 세 개를 임시 스키마에 만들고, 컴파일된 SQL의 합성 mart 스키마를 그 임시 스키마로 바꿔 돌립니다."""
    try:
        owner = Warehouse.from_environment()
        with owner.connect():
            pass
    except Exception as error:  # noqa: BLE001
        pytest.skip(f"PostgreSQL에 연결할 수 없음: {type(error).__name__}")
    schema = f"sql_analyses_test_{secrets.token_hex(4)}"
    with owner.connect() as connection:
        connection.execute(f"CREATE SCHEMA {schema}")
        connection.execute(f"CREATE TABLE {schema}.fct_card_spending_monthly "
                           "(base_month integer, region_key text, age_group text, amount bigint, payment_count bigint)")
        connection.execute(f"CREATE TABLE {schema}.dim_region (region_key text, province text)")
        connection.execute(f"CREATE TABLE {schema}.dim_age_group (age_group text, is_future_customer boolean)")
        with connection.cursor() as cursor:
            cursor.executemany(f"INSERT INTO {schema}.fct_card_spending_monthly VALUES (%s, %s, %s, %s, %s)", SMALL_ROWS)
            cursor.executemany(f"INSERT INTO {schema}.dim_region VALUES (%s, %s)",
                               [("서울특별시 종로구", "서울특별시"), ("부산광역시 중구", "부산광역시")])
            cursor.executemany(f"INSERT INTO {schema}.dim_age_group VALUES (%s, %s)",
                               [("20대", False), ("60대이상", True)])

    def run_small(name):
        sql, count = re.subn(rf'"[^"]+"\."{MART_SCHEMA}"\.', f'"{schema}".', compiled_sql(name))
        assert count > 0, "스키마를 바꾸지 못함 (컴파일 결과 모양이 달라짐)"
        return run(owner, sql)

    yield run_small
    with owner.connect() as connection:
        connection.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")


def pick(frame, month, province):
    return frame[(frame["base_month"] == month) & (frame["province"] == province)].iloc[0]


@pytest.mark.integration
def test_missing_month_leaves_change_empty(small):
    result = to_float(small("01_monthly_change_lag"), ["amount_change_vs_prev_month", "amount_change_vs_prev_row"])
    seoul = "서울특별시"
    assert pick(result, 202512, seoul)["amount_change_vs_prev_month"] != pick(result, 202512, seoul)["amount_change_vs_prev_month"]  # 첫 달: NaN
    assert pick(result, 202601, seoul)["amount_change_vs_prev_month"] == pytest.approx(10)      # 해가 바뀌어도 12월과 비교
    assert np.isnan(pick(result, 202603, seoul)["amount_change_vs_prev_month"])                 # 2월이 빠짐 → 비움
    assert pick(result, 202603, seoul)["amount_change_vs_prev_row"] == pytest.approx(20)        # LAG만 쓰면 1월과 비교해 틀림
    busan = "부산광역시"
    assert pick(result, 202601, busan)["amount_change_vs_prev_month"] == pytest.approx(-20)     # 시도마다 따로 비교
    assert pick(result, 202602, busan)["amount_change_vs_prev_month"] == pytest.approx(10)


@pytest.mark.integration
def test_missing_month_is_dropped_from_decomposition(small):
    result = to_float(small("04_change_decomposition"), ["change", "count_effect", "price_effect"])
    assert sorted(zip(result["base_month"], result["province"])) == [
        (202601, "부산광역시"), (202601, "서울특별시"), (202602, "부산광역시")]                # 2026-03 서울은 만들지 않음
    seoul = pick(result, 202601, "서울특별시")
    assert (seoul["count_effect"], seoul["price_effect"], seoul["change"]) == pytest.approx((0, 200, 200))
    busan = pick(result, 202601, "부산광역시")                                                   # 5건 → 8건, 건당 100 → 50
    assert (busan["count_effect"], busan["price_effect"], busan["change"]) == pytest.approx((225, -325, -100))
    busan = pick(result, 202602, "부산광역시")
    assert (busan["count_effect"], busan["price_effect"], busan["change"]) == pytest.approx((-320, 360, 40))


@pytest.mark.integration
def test_age_share_by_hand_and_zero_without_60_plus(small):
    result = to_float(small("03_age_structure"), ["age_amount_share", "age_60_plus_amount_share"])
    seoul_jan = result[(result["base_month"] == 202601) & (result["province"] == "서울특별시")]
    assert set(seoul_jan["age_60_plus_amount_share"].round(9)) == {round(1200 / 2200 * 100, 9)}
    busan = result[result["province"] == "부산광역시"]
    assert (busan["age_60_plus_amount_share"] == 0).all()                  # 60대 이상 결제가 없는 시도는 0 (정답지도 0)
    assert (busan["age_amount_share"] == 100).all()
