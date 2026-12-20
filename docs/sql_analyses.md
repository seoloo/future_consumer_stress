# SQL 분석 쿼리 모음

대시보드와 분석 문서에 나온 숫자를 SQL로 다시 뽑고, 정답지와 같은지 테스트로 맞춰 보는 쿼리 모음입니다. 보여 주려고 만든 것이 아니라 **맞춰 보려고** 만든 것이라, 쿼리마다 비교할 정답지가 있습니다(06만 보여 주기용). 설계 기록은 [29](notes/29_sql_analyses.md)에 있습니다.

- 위치: `dbt/analyses/` (dbt가 SQL로 컴파일만 하고 표는 만들지 않습니다)
- 표는 `{{ ref('...') }}`로만 부릅니다. 원본(`mart`)과 합성(`synthetic_mart`)은 dbt의 `--target`이 고르고, 쿼리에는 스키마 이름을 쓰지 않습니다.
- 아래 결과 예시는 모두 **합성 데이터**(`synthetic_mart`, 서울특별시)입니다. 원본의 상세 집계는 싣지 않습니다.

## 쿼리 목록

| # | 파일 | 질문 | SQL 기법 | 정답지 |
|---|---|---|---|---|
| 01 | `01_monthly_change_lag.sql` | 이번 달 이용금액이 달력상 전 달보다 몇 % 늘었나 | `LAG`, 이름 붙인 윈도, `CASE` | `mart_kpi_monthly.amount_change_vs_prev_month` |
| 02 | `02_amount_per_payment.sql` | 결제 한 건에 평균 얼마를 썼나 | `SUM ÷ SUM`, `NULLIF` | `mart_kpi_monthly.amount_per_payment` |
| 03 | `03_age_structure.sql` | 연령대별 몫과 60대 이상 비중은 | 비율 윈도(`SUM OVER`), `FILTER` | `mart_kpi_monthly.age_60_plus_amount_share` |
| 04 | `04_change_decomposition.sql` | 금액 변화는 건수 때문인가, 건당 금액 때문인가 | CTE, `LAG`, 샤플리 중간값 공식 | `change_decomposition.volume_price` (파이썬) |
| 05 | `05_market_type_counts.sql` | 상권 4유형이 지역별로 몇 곳인가 | `GROUP BY`, `CASE` | `gold_market_type_counts` |
| 06 | `06_top_industries_by_province.sql` | 최근 달에 시도별로 금액이 큰 업종 상위 3개 | `ROW_NUMBER` | 없음 (순서와 개수만 확인) |

## 쿼리별 설명과 결과 예시

### 01 월별 전월 대비 (LAG)

`LAG`는 '바로 앞 줄'을 가져옵니다. 중간 달이 빠지면 앞 줄이 두 달 전이라, 그대로 쓰면 두 달 사이 변화가 전월 대비처럼 보입니다. 쿼리는 앞 줄의 달이 달력상 한 달 전인지(`202601`의 한 달 전은 `202512`) 확인하고 아니면 비웁니다. 정답지(`mart_kpi_monthly`)와 같은 규칙입니다. `amount_change_vs_prev_row`는 확인 없이 `LAG`만 쓴 값으로, 빠진 달이 없으면 같고 있으면 틀리는 모양을 보여 주려고 남겼습니다.

| base_month | province | amount | prev_month_amount | amount_change_vs_prev_month (%) |
|---|---|---|---|---|
| 202601 | 서울특별시 | 1,152,742,170,000 | (없음) | (없음) |
| 202602 | 서울특별시 | 1,149,071,690,000 | 1,152,742,170,000 | -0.32 |
| 202605 | 서울특별시 | 1,134,347,440,000 | 1,118,974,380,000 | 1.37 |

### 02 건당 이용금액 (SUM ÷ SUM)

한 달의 이용금액 합을 건수 합으로 나눕니다. 칸마다 건당 금액을 구해 평균 내면 결제가 적은 칸도 같은 무게를 가져 틀립니다. `avg_of_cell_ratios`가 그 틀린 값입니다.

| base_month | amount_per_payment (원) | avg_of_cell_ratios (원, 틀린 방법) |
|---|---|---|
| 202601 | 19,955.40 | 34,585.20 |
| 202602 | 19,838.11 | 34,568.91 |
| 202605 | 19,863.47 | 34,406.15 |

### 03 연령대 구성과 60대 이상 비중 (FILTER, 비율 윈도)

한 줄이 (달, 시도, 연령대)입니다. `age_amount_share`는 같은 (달, 시도) 합계 대비 그 연령대의 몫(`SUM(amount) OVER`), `age_60_plus_amount_share`는 `FILTER (WHERE is_future_customer)`로 60대 이상만 더해 나눈 값이라 같은 (달, 시도)의 모든 줄에 같은 값이 들어갑니다. 60대 이상 결제가 없으면 0입니다.

| base_month | age_group | age_amount_share (%) | age_60_plus_amount_share (%) |
|---|---|---|---|
| 202605 | 20대이하 | 4.49 | 14.74 |
| 202605 | 20대 | 17.57 | 14.74 |
| 202605 | 30대 | 21.51 | 14.74 |
| 202605 | 40대 | 23.26 | 14.74 |
| 202605 | 50대 | 18.43 | 14.74 |
| 202605 | 60대이상 | 14.74 | 14.74 |

### 04 건수 효과와 건당 금액 효과 (CTE, 샤플리 중간값)

이용금액 = 건수 N × 건당 금액 P. 건수 효과 = ΔN × (P0 + P1) / 2, 건당 효과 = ΔP × (N0 + N1) / 2이고 둘을 더하면 이용금액 변화와 정확히 같습니다. 지난달이 없는 달(첫 달, 빠진 달의 다음 달)은 줄을 만들지 않습니다. 파이썬 `volume_price`와 시도 단위로 같아야 하고, 변화는 정답지의 (이번 달 − 지난달)과도 같아야 합니다.

| base_month | change | count_effect | price_effect |
|---|---|---|---|
| 202602 | -3,670,480,000 | 3,113,941,888 | -6,784,421,888 |
| 202605 | 15,373,060,000 | 2,628,701,793 | 12,744,358,207 |

### 05 상권 유형별 건수 (GROUP BY, CASE)

분석 대상 상권을 유형별로 세고 `CASE`로 서울, 부산, 경기 열로 펼칩니다. 읽기 계정은 mart만 읽을 수 있어 Gold 대신 mart의 진단 표(`fct_market_diagnosis`)에서 셉니다. 정답지(Gold)는 테스트가 파이프라인 계정으로 읽습니다.

| market_type | seoul | busan | gyeonggi | total |
|---|---|---|---|---|
| 구조취약형 | 44 | 27 | 35 | 106 |
| 지속성장형 | 1 | 3 | 13 | 17 |
| 착시성장형 | 21 | 12 | 13 | 46 |
| 회복기회형 | 2 | 1 | 24 | 27 |

### 06 시도별 업종 상위 N (ROW_NUMBER, 보여 주기용)

가장 최근 달에 시도마다 업종을 금액 순으로 줄 세워 상위 N개(기본 3, `--vars "{top_n: 5}"`)를 고릅니다. 금액이 같으면 업종 이름순이라 순서가 늘 같습니다.

| province | rank_in_province | industry_name | amount (원) | province_amount_share (%) |
|---|---|---|---|---|
| 서울특별시 | 1 | 일반한식 | 251,591,610,000 | 22.20 |
| 서울특별시 | 2 | 대형할인점 | 216,113,890,000 | 19.07 |
| 서울특별시 | 3 | 편의점 | 185,689,240,000 | 16.39 |

## 실행

저장소 루트, PowerShell. 먼저 `docker compose up -d`로 서비스를 띄우고, 합성 dbt build, 읽기 계정 설정이 끝나 있어야 합니다.

```powershell
docker compose run --rm dbt compile --target synthetic --vars "{raw_schema: raw_synthetic}"
```

```powershell
.venv\Scripts\python -m pytest -q -rs tests\test_sql_analyses.py
```

컴파일된 SQL은 `dbt/target/compiled/future_stress/analyses/`에 생깁니다. DB나 컴파일 결과가 없으면 통합 테스트는 건너뜁니다(`-rs`로 이유를 봄).

## 테스트가 확인하는 것

- 소스 점검: 파일마다 머리말 주석(묻는 것, 쓰는 표, 정답지)이 있고, `ref()`만 쓰고 스키마 이름을 직접 쓰지 않음
- 합성 mart 전체: 01 ~ 05가 정답지와 모든 달 × 시도에서 같음(부동소수점은 상대 오차 1e-9)
- 한 달을 뺀 작은 표(서울은 2026-02 없음, 해가 바뀜): 빠진 달의 다음 달은 비움, LAG만 쓰면 틀리는 값이 나옴, 분해는 그 달을 만들지 않음, 60대 이상 결제가 없으면 0
