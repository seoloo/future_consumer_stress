"""KPI 이상 탐지 모델(mart_kpi_anomaly)이 의도대로 급등, 급락만 잡는지. (기록: docs/notes/30_kpi_anomaly.md)

1. 합성 mart의 결과를 파이썬(numpy)으로 다시 계산한 값과 맞춰 봅니다.
2. 합성 데이터 복사본에 급등, 급락을 일부러 심어 그 칸만 잡히는지 봅니다. 지난달이 빠진 칸은 크게 뛰어도 판정하지 않습니다.
3. 손으로 만든 작은 표로 MAD가 0일 때, 최소 금액 미만일 때, 칸 수가 모자랄 때, 서울, 부산, 경기가 아닐 때를 봅니다.
컴파일 결과나 DB가 없으면 통합 테스트는 건너뜁니다. CI는 dbt build, dbt compile 뒤에 이 파일만 따로 다시 돌립니다.
"""

import re
import secrets
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from future_stress import config
from future_stress.io_utils import read_env_value
from future_stress.storage.warehouse import Warehouse

MODEL = config.PROJECT_ROOT / "dbt" / "models" / "mart" / "mart_kpi_anomaly.sql"
COMPILED = config.PROJECT_ROOT / "dbt" / "target" / "compiled" / "future_stress" / "models" / "mart" / "mart_kpi_anomaly.sql"
MART_SCHEMA = "synthetic_mart"
THRESHOLD = 3.5
MIN_AMOUNT = 100_000_000
PROVINCES = {"서울특별시", "부산광역시", "경기도"}


# ===========================================================================
# 소스 점검 (DB 없이)
# ===========================================================================

def test_model_documents_rule_and_uses_ref_only():
    text = MODEL.read_text(encoding="utf-8")
    for word in ("robust z", "0.6745", "MAD", "최소 금액", "급등", "급락"):
        assert word in text, f"머리말에 '{word}'가 없음"
    assert "{{ ref('fct_card_spending_monthly') }}" in text
    assert not re.search(r"\b(synthetic_)?(mart|gold|silver|raw)\.\w", text), "스키마를 직접 씀"


# ===========================================================================
# 실행 도우미
# ===========================================================================

def compiled_sql():
    if not COMPILED.exists():
        pytest.skip(f"컴파일된 SQL이 없음 (dbt compile 전): {COMPILED.name}")
    return COMPILED.read_text(encoding="utf-8")


def run(warehouse, query):
    with warehouse.connect() as connection:
        cursor = connection.execute(query)
        columns = [column.name for column in cursor.description]
        frame = pd.DataFrame(cursor.fetchall(), columns=columns)
    for column in ("amount", "prev_month_amount", "amount_change_vs_prev_month", "median_change", "mad", "robust_z"):
        if column in frame:
            frame[column] = pd.to_numeric(frame[column], errors="coerce").astype(float)
    return frame


def owner_warehouse():
    try:
        owner = Warehouse.from_environment()
        with owner.connect():
            pass
    except Exception as error:  # noqa: BLE001
        pytest.skip(f"PostgreSQL에 연결할 수 없음: {type(error).__name__}")
    return owner


def run_in_schema(owner, schema):
    """컴파일된 SQL의 합성 mart 스키마를 임시 스키마로 바꿔 돌림."""
    sql, count = re.subn(rf'"[^"]+"\."{MART_SCHEMA}"\.', f'"{schema}".', compiled_sql())
    assert count > 0, "스키마를 바꾸지 못함 (컴파일 결과 모양이 달라짐)"
    return run(owner, sql)


@pytest.fixture(scope="module")
def reader():
    """읽기 전용 계정으로 합성 mart를 읽음. 없으면 건너뜀."""
    try:
        user, password = read_env_value("BI_READER_USER"), read_env_value("BI_READER_PASSWORD")
        warehouse = Warehouse.from_environment(user=user, password=password)
        with warehouse.connect() as connection:
            if connection.execute(f"SELECT to_regclass('{MART_SCHEMA}.mart_kpi_anomaly')").fetchone()[0] is None:
                pytest.skip("synthetic_mart.mart_kpi_anomaly가 없음 (합성 dbt build 전)")
    except pytest.skip.Exception:
        raise
    except Exception as error:  # noqa: BLE001
        pytest.skip(f"읽기 계정으로 PostgreSQL에 연결할 수 없음: {type(error).__name__}")
    return warehouse


@pytest.fixture(scope="module")
def baseline(reader):
    return run(reader, f"SELECT * FROM {MART_SCHEMA}.mart_kpi_anomaly")


# ===========================================================================
# 합성 mart를 파이썬으로 다시 계산
# ===========================================================================

@pytest.mark.integration
def test_mart_matches_independent_python_calculation(baseline):
    assert set(baseline["province"]) == PROVINCES                      # 17개 시도가 있어도 이 셋만
    first = baseline["base_month"].min()
    assert baseline[baseline["base_month"] == first]["prev_month_amount"].isna().all()   # 첫 달은 지난달이 없음
    assert not baseline[baseline["prev_month_amount"].isna()]["is_judged"].any()          # 지난달 없는 칸은 판정 안 함
    assert baseline[baseline["prev_month_amount"].isna()]["robust_z"].isna().all()
    judged_total = 0
    for month, group in baseline.groupby("base_month"):
        cells = group[group["is_judged"]]
        judged_total += len(cells)
        if cells.empty:
            assert group["robust_z"].isna().all()
            continue
        change = cells["amount_change_vs_prev_month"]
        median = change.median()
        mad = (change - median).abs().median()
        expected = 0.6745 * (change - median) / mad
        assert np.allclose(cells["robust_z"], expected, rtol=1e-9, atol=1e-9), month
        flagged = cells[cells["anomaly"].notna()]
        assert set(flagged.index) == set(expected[expected.abs() > THRESHOLD].index), month
        assert (flagged["anomaly"] == np.where(flagged["robust_z"] > 0, "급등", "급락")).all()
        assert (cells["amount"] >= MIN_AMOUNT).all() and (cells["prev_month_amount"] >= MIN_AMOUNT).all()
        assert group[~group["is_judged"]]["robust_z"].isna().all()
    assert judged_total > 0


# ===========================================================================
# 합성 데이터 복사본에 급등, 급락을 심기
# ===========================================================================

@pytest.fixture(scope="module")
def planted(baseline):
    """합성 mart의 결제 표를 복사해 마지막 달의 칸 셋에 급등, 급락, 지난달 없는 급등을 심고 모델을 돌림."""
    owner = owner_warehouse()
    last = baseline["base_month"].max()
    prev_last = int(pd.Timestamp(str(last) + "01").to_period("M").__sub__(1).strftime("%Y%m"))
    quiet = baseline[(baseline["base_month"] == last) & baseline["is_judged"] & baseline["anomaly"].isna()
                     & (baseline["robust_z"].abs() < 1)].sort_values(["region_key", "industry_code"])
    assert len(quiet) >= 3
    spike, drop, no_prev = [tuple(row) for row in quiet[["region_key", "industry_code"]].head(3).to_numpy()]
    schema = f"kpi_anomaly_test_{secrets.token_hex(4)}"
    with owner.connect() as connection:
        connection.execute(f"CREATE SCHEMA {schema}")
        connection.execute(f"CREATE TABLE {schema}.fct_card_spending_monthly AS SELECT * FROM {MART_SCHEMA}.fct_card_spending_monthly")
        connection.execute(f"CREATE TABLE {schema}.dim_region AS SELECT * FROM {MART_SCHEMA}.dim_region")
        for (region, industry), factor in ((spike, 3), (drop, 0.3), (no_prev, 5)):
            connection.execute(
                f"UPDATE {schema}.fct_card_spending_monthly SET amount = round(amount * %s) "
                "WHERE base_month = %s AND region_key = %s AND industry_code = %s", (factor, int(last), region, industry))
        connection.execute(
            f"DELETE FROM {schema}.fct_card_spending_monthly WHERE base_month = %s AND region_key = %s AND industry_code = %s",
            (int(prev_last), *no_prev))                                  # 지난달을 지움
    result = run_in_schema(owner, schema)
    yield {"result": result, "last": last, "spike": spike, "drop": drop, "no_prev": no_prev}
    with owner.connect() as connection:
        connection.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")


def pick(frame, month, cell):
    one = frame[(frame["base_month"] == month) & (frame["region_key"] == cell[0]) & (frame["industry_code"] == cell[1])]
    assert len(one) == 1
    return one.iloc[0]


@pytest.mark.integration
def test_planted_spike_and_drop_are_caught(planted, baseline):
    result, last = planted["result"], planted["last"]
    spike, drop = pick(result, last, planted["spike"]), pick(result, last, planted["drop"])
    assert spike["anomaly"] == "급등" and spike["robust_z"] > THRESHOLD
    assert drop["anomaly"] == "급락" and drop["robust_z"] < -THRESHOLD
    # 심은 칸이 아닌데 새로 잡힌 칸은 없음 (원래 잡히던 칸은 그대로 있을 수 있음)
    flagged_now = set(map(tuple, result[(result["base_month"] == last) & result["anomaly"].notna()][["region_key", "industry_code"]].to_numpy()))
    flagged_before = set(map(tuple, baseline[(baseline["base_month"] == last) & baseline["anomaly"].notna()][["region_key", "industry_code"]].to_numpy()))
    planted_cells = {planted["spike"], planted["drop"]}
    assert flagged_now - flagged_before == planted_cells
    # 심은 달 이전 달들은 달라지지 않음
    # (지난달을 지운 칸은 그 달 줄 자체가 사라지므로 두 쪽 모두에서 뺌)
    def without_deleted(frame):
        gone = (frame["region_key"] == planted["no_prev"][0]) & (frame["industry_code"] == planted["no_prev"][1])
        return frame[(frame["base_month"] < last) & ~gone]
    earlier = without_deleted(result).sort_values(["base_month", "region_key", "industry_code"], ignore_index=True)
    before = without_deleted(baseline).sort_values(["base_month", "region_key", "industry_code"], ignore_index=True)
    assert earlier["anomaly"].fillna("").tolist() == before["anomaly"].fillna("").tolist()


@pytest.mark.integration
def test_cell_without_previous_month_is_not_judged(planted):
    cell = pick(planted["result"], planted["last"], planted["no_prev"])
    assert cell["amount"] > 0                                           # 5배로 크게 뛴 칸이지만
    assert np.isnan(cell["prev_month_amount"]) and np.isnan(cell["amount_change_vs_prev_month"])
    assert not cell["is_judged"] and np.isnan(cell["robust_z"]) and pd.isna(cell["anomaly"])


# ===========================================================================
# 손으로 만든 작은 표
# ===========================================================================

def build_small(owner, rows, regions):
    schema = f"kpi_anomaly_small_{secrets.token_hex(4)}"
    with owner.connect() as connection:
        connection.execute(f"CREATE SCHEMA {schema}")
        connection.execute(f"CREATE TABLE {schema}.fct_card_spending_monthly "
                           "(base_month integer, region_key text, industry_code text, amount bigint)")
        connection.execute(f"CREATE TABLE {schema}.dim_region "
                           "(region_key text, province text, has_future_stress boolean)")
        with connection.cursor() as cursor:
            cursor.executemany(f"INSERT INTO {schema}.fct_card_spending_monthly VALUES (%s, %s, %s, %s)", rows)
            cursor.executemany(f"INSERT INTO {schema}.dim_region VALUES (%s, %s, %s)", regions)
    return schema


def drop_schema(owner, schema):
    with owner.connect() as connection:
        connection.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")


def two_month_rows(changes, prefix="서울특별시 구", base=1_000_000_000):
    """칸마다 1월 금액 base, 2월은 변화율(%)만큼 바꾼 금액."""
    rows, regions = [], []
    for i, change in enumerate(changes):
        region = f"{prefix}{i:02d}"
        regions.append((region, prefix.split()[0], True))
        rows += [(202601, region, "A", base), (202602, region, "A", round(base * (1 + change / 100)))]
    return rows, regions


@pytest.mark.integration
def test_small_table_hand_calculated_z_and_both_directions():
    owner = owner_warehouse()
    changes = [i % 5 for i in range(40)] + [50, -50]                    # 중앙값 2, MAD 1
    rows, regions = two_month_rows(changes)
    schema = build_small(owner, rows, regions)
    try:
        result = run_in_schema(owner, schema)
    finally:
        drop_schema(owner, schema)
    feb = result[result["base_month"] == 202602].reset_index(drop=True)
    assert (feb["median_change"].iloc[0], feb["mad"].iloc[0], feb["judged_cells"].iloc[0]) == pytest.approx((2, 1, 42))
    by_change = feb.assign(change=feb["amount_change_vs_prev_month"].round(6)).set_index("change")
    assert by_change.loc[50.0, "robust_z"] == pytest.approx(0.6745 * 48)
    assert by_change.loc[50.0, "anomaly"] == "급등"
    assert by_change.loc[-50.0, "robust_z"] == pytest.approx(0.6745 * -52)
    assert by_change.loc[-50.0, "anomaly"] == "급락"
    assert feb["anomaly"].notna().sum() == 2                            # 나머지 40칸은 잡히지 않음
    assert result[result["base_month"] == 202601]["robust_z"].isna().all()   # 첫 달은 비교할 지난달이 없음


@pytest.mark.integration
def test_small_table_mad_zero_is_not_judged():
    owner = owner_warehouse()
    changes = [10] * 40 + [80]                                          # 거의 다 같은 변화율이라 MAD가 0
    rows, regions = two_month_rows(changes)
    schema = build_small(owner, rows, regions)
    try:
        result = run_in_schema(owner, schema)
    finally:
        drop_schema(owner, schema)
    feb = result[result["base_month"] == 202602]
    assert feb["mad"].iloc[0] == 0 and feb["judged_cells"].iloc[0] == 41
    assert feb["robust_z"].isna().all() and feb["anomaly"].isna().all()   # 0으로 나누지 않고 판정을 건너뜀
    assert feb["is_judged"].all()                                         # 판정 대상이긴 하나 z를 못 구함


@pytest.mark.integration
def test_small_table_min_amount_cells_and_few_cells_and_other_provinces():
    owner = owner_warehouse()
    rows, regions = two_month_rows([i % 5 for i in range(40)] + [50])
    tiny_rows, tiny_regions = two_month_rows([900], prefix="서울특별시 소", base=1_000_000)     # 소액 칸이 10배로 뜀
    other_rows, other_regions = two_month_rows([900], prefix="제주특별자치도 구")                  # 대상 시도가 아님
    other_regions = [(region, province, False) for region, province, _ in other_regions]
    schema = build_small(owner, rows + tiny_rows + other_rows, regions + tiny_regions + other_regions)
    few_rows, few_regions = two_month_rows([i % 5 for i in range(9)] + [50])                      # 판정 대상이 10칸뿐
    few_schema = build_small(owner, few_rows, few_regions)
    try:
        result = run_in_schema(owner, schema)
        few = run_in_schema(owner, few_schema)
    finally:
        drop_schema(owner, schema)
        drop_schema(owner, few_schema)
    assert set(result["province"]) == {"서울특별시"}                                                # 제주는 빠짐
    tiny = result[(result["base_month"] == 202602) & result["region_key"].str.startswith("서울특별시 소")].iloc[0]
    assert tiny["amount_change_vs_prev_month"] == pytest.approx(900) and not tiny["is_judged"]
    assert np.isnan(tiny["robust_z"]) and pd.isna(tiny["anomaly"])                                  # 변화율은 보이나 판정은 안 함
    big = result[(result["base_month"] == 202602) & result["is_judged"] & (result["amount_change_vs_prev_month"] > 40)]
    assert len(big) == 1 and big["anomaly"].iloc[0] == "급등"                                       # 소액 칸이 중앙값을 흔들지 않음
    assert few["robust_z"].isna().all() and few["anomaly"].isna().all()                            # 칸이 모자라면 판정 안 함
