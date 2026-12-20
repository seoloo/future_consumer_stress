"""Tableau가 읽을 mart 표를 CSV로 내보내기 (Phase 5-2).

왜 CSV로 내보내나요?
    무료 Tableau Public은 PostgreSQL에 바로 붙지 못하고 파일(CSV, 엑셀)만 읽습니다.
    그래서 dbt mart 표를 표마다 CSV 한 개로 내보내고, Tableau에서는 이 CSV들을 관계(relationship)로 잇습니다.
    표 구조(사실 표 + 기준 표)와 열 이름은 mart 그대로라, 나중에 유료 Tableau Desktop으로 PostgreSQL에
    바로 붙여도 통합 문서의 계산 필드는 그대로 씁니다. (기록: docs/notes/23_tableau.md)

왜 읽기 계정(bi_reader)으로 읽나요?
    내보내기는 mart만 읽으면 됩니다. mart SELECT 권한만 있는 계정으로 읽어서, 이 스크립트가 무엇을 하든
    raw, silver, gold를 읽거나 바꿀 수 없게 합니다. (storage/bi_reader.py)

원본 / 합성
    Tableau Public에 올린 통합 문서는 누구나 데이터까지 내려받을 수 있습니다. 원본 카드 결제 집계는 공개할 수
    없으므로 공개용은 합성(synthetic_mart)으로 만들고, 원본은 이 PC에서만 봅니다. 두 폴더 모두 git에 올리지 않습니다.

내보낸 뒤 무엇을 확인하나요?
    tableau/README.md의 계산 필드와 같은 식을 파이썬으로 계산해 KPI 정답지(mart_kpi_monthly)와 비교합니다.
    다르면 CSV를 쓰지 않고 멈춥니다. 특히 Tableau의 '지난달'(LOOKUP)은 바로 앞 줄을 보므로, 빠진 달이 있으면
    달력상 전 달을 쓰는 정답지와 달라집니다. 그런 달이 있으면 여기서 먼저 알려 줍니다.

실행 (저장소 루트에서, docker compose up -d, dbt build, bi_reader 설정 뒤)
    .venv\\Scripts\\python -m future_stress.ops.tableau_export --dataset 합성
"""

import argparse
import math
from decimal import Decimal

import pandas as pd
import psycopg
from psycopg import sql

from .. import config
from ..io_utils import read_env_value
from ..storage.warehouse import Warehouse

# 데이터 이름 → (읽을 스키마, 내보낼 폴더). 폴더 이름은 Tableau 파일 경로에 들어가서 영문으로 둠
DATASETS = {
    "원본": ("mart", "original"),
    "합성": ("synthetic_mart", "synthetic"),
}

# 내보내는 표 = dbt/models/mart/*.sql 중 화면에 쓰는 것 (상태 점검 health.MART_TABLES에서 칸별 이상 탐지 표만 뺌, 화면에 쓰지 않음)
NOT_EXPORTED = {"mart_kpi_anomaly"}
MART_TABLES = sorted(path.stem for path in (config.PROJECT_ROOT / "dbt" / "models" / "mart").glob("*.sql")
                     if path.stem not in NOT_EXPORTED)

TABLEAU_DATA_DIR = config.PROJECT_ROOT / "tableau" / "data"

# 같은 값으로 볼 차이 (상대 오차). 소수 계산 순서 차이만 넘깁니다.
TOLERANCE = 1e-9

# 정답지와 비교하는 KPI 열
KPI_COLUMNS = ["amount", "payment_count", "amount_per_payment", "prev_month_amount",
               "amount_change_vs_prev_month", "age_60_plus_amount_share"]


def tidy_numbers(frame):
    """PostgreSQL numeric(Decimal)을 숫자로. 정수인 열은 정수로 둬서 CSV에 '123.0'이 아니라 '123'으로 씁니다."""
    frame = frame.copy()
    for column in frame.columns:
        values = frame[column]
        if not values.map(lambda value: isinstance(value, Decimal)).any():
            continue
        numbers = values.astype(float)
        whole = numbers.dropna()
        frame[column] = numbers.astype("Int64") if (whole == whole.round()).all() else numbers
    return frame


def read_mart(connect, schema, tables=MART_TABLES):
    """mart 표 전체를 {표 이름: DataFrame}으로. 가장 큰 결제 사실 표도 십몇만 줄이라 한 번에 읽습니다."""
    frames = {}
    with connect() as connection:
        connection.read_only = True        # 읽기 계정이라 이미 못 바꾸지만, 한 번 더 막음
        for table in tables:
            cursor = connection.execute(sql.SQL("SELECT * FROM {}.{}").format(
                sql.Identifier(schema), sql.Identifier(table)))
            columns = [column.name for column in cursor.description]
            frames[table] = tidy_numbers(pd.DataFrame(cursor.fetchall(), columns=columns))
    return frames


def tableau_kpi(frames):
    """tableau/README.md 계산 필드와 같은 식으로 월 × 시도 KPI를 계산합니다.

    이용금액            SUM([amount])
    건당 이용금액       SUM([amount]) / SUM([payment_count])          합계끼리 나눔
    지난달 이용금액     LOOKUP(SUM([amount]), -1)                    시도 안에서 달 순서로 바로 앞 줄
    전월 대비 증감률    (SUM([amount]) / [지난달 이용금액] - 1) * 100
    60대 이상 비중      SUM(IF [is_future_customer] THEN [amount] END) / SUM([amount]) * 100
    """
    spending = (frames["fct_card_spending_monthly"]
                .merge(frames["dim_region"][["region_key", "province"]], on="region_key", how="left")
                .merge(frames["dim_age_group"][["age_group", "is_future_customer"]], on="age_group", how="left"))
    amount = spending["amount"].astype(float)
    spending = spending.assign(amount=amount, payment_count=spending["payment_count"].astype(float),
                               future_amount=amount.where(spending["is_future_customer"].astype(bool), 0.0))
    kpi = (spending.groupby(["base_month", "province"], as_index=False)
           [["amount", "payment_count", "future_amount"]].sum()
           .sort_values(["province", "base_month"], ignore_index=True))
    kpi["amount_per_payment"] = kpi["amount"] / kpi["payment_count"]
    kpi["prev_month_amount"] = kpi.groupby("province")["amount"].shift(1)       # LOOKUP(…, -1): 바로 앞 줄
    kpi["amount_change_vs_prev_month"] = (kpi["amount"] / kpi["prev_month_amount"] - 1) * 100
    kpi["age_60_plus_amount_share"] = kpi["future_amount"] / kpi["amount"] * 100
    return kpi[["base_month", "province", *KPI_COLUMNS]]


def _same(left, right):
    left_missing = left is None or (isinstance(left, float) and math.isnan(left)) or left is pd.NA
    right_missing = right is None or (isinstance(right, float) and math.isnan(right)) or right is pd.NA
    if left_missing or right_missing:
        return left_missing and right_missing
    return math.isclose(float(left), float(right), rel_tol=TOLERANCE, abs_tol=TOLERANCE)


def compare_with_answer_key(tableau, answer_key):
    """Tableau 식으로 계산한 KPI와 정답지가 다른 칸을 '어느 달, 시도, 무슨 열'로 돌려줍니다. 빈 목록이면 같음."""
    keys = ["base_month", "province"]
    merged = tableau.merge(answer_key[keys + KPI_COLUMNS], on=keys, how="outer",
                           suffixes=("_tableau", "_answer"), indicator=True)
    problems = []
    for row in merged.to_dict("records"):
        where = f"{row['base_month']} {row['province']}"
        if row["_merge"] != "both":
            problems.append(f"{where}: {'정답지' if row['_merge'] == 'left_only' else 'Tableau 계산'}에 없는 달")
            continue
        for column in KPI_COLUMNS:
            mine, answer = row[f"{column}_tableau"], row[f"{column}_answer"]
            if not _same(mine, answer):
                problems.append(f"{where} {column}: Tableau 식 {mine}, 정답지 {answer}")
    return problems


def write_csvs(frames, out_dir):
    """표마다 CSV 한 개. UTF-8(BOM 없음)은 Tableau 텍스트 파일 연결의 기본 인코딩입니다."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written = {}
    for table, frame in frames.items():
        path = out_dir / f"{table}.csv"
        frame.to_csv(path, index=False, encoding="utf-8")
        written[table] = (path, len(frame))
    return written


def export(connect, dataset, out_root=TABLEAU_DATA_DIR):
    """읽기 → 정답지와 비교 → 같을 때만 CSV를 씁니다. 다르면 ValueError (다른 칸 목록)."""
    schema, folder = DATASETS[dataset]
    frames = read_mart(connect, schema)
    problems = compare_with_answer_key(tableau_kpi(frames), frames["mart_kpi_monthly"])
    if problems:
        raise ValueError("Tableau 계산 필드 식이 정답지와 다릅니다:\n  " + "\n  ".join(problems[:20]))
    return write_csvs(frames, out_root / folder)


def main():
    parser = argparse.ArgumentParser(description="mart 표를 Tableau용 CSV로 내보내기 (읽기 계정 사용)")
    parser.add_argument("--dataset", choices=list(DATASETS), default="합성",
                        help="합성: Tableau Public에 올리는 용 (기본), 원본: 이 PC에서만 보는 용")
    args = parser.parse_args()
    try:
        reader, password = read_env_value("BI_READER_USER"), read_env_value("BI_READER_PASSWORD")
    except ValueError:
        raise SystemExit("[중단] .env에 BI_READER_USER, BI_READER_PASSWORD가 없습니다. "
                         "'python -m future_stress.storage.local_env' → "
                         "'python -m future_stress.storage.bi_reader'를 먼저 실행해 주세요.") from None
    warehouse = Warehouse.from_environment(user=reader, password=password)
    try:
        written = export(warehouse.connect, args.dataset)
    except psycopg.OperationalError:
        raise SystemExit("[중단] PostgreSQL에 연결할 수 없습니다. 'docker compose up -d'로 띄운 뒤 다시 실행해 주세요.") from None
    except psycopg.errors.InsufficientPrivilege:
        raise SystemExit("[중단] 읽기 계정에 mart 권한이 없습니다. "
                         "'python -m future_stress.storage.bi_reader'를 실행해 주세요.") from None
    except ValueError as error:
        raise SystemExit(f"[중단] {error}") from None
    print(f"{args.dataset} mart → Tableau CSV ({len(written)}개 표, 정답지와 KPI 일치)")
    for table, (path, rows) in written.items():
        print(f"  {rows:>9,}행  {path.relative_to(config.PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
