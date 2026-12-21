# Tableau 화면

dbt `mart` 스키마를 Tableau로 보는 곳입니다. 지표 정의는 [KPI 정의서](../docs/metrics.md), 표, 열 설명은 [데이터 사전](../docs/warehouse/README.md), 이렇게 만든 이유는 [설계 기록 23](../docs/notes/23_tableau.md)에 있습니다.

![첫 화면 (합성 데이터)](../docs/dashboard/tableau_first_screen.png)

공개 링크: [Tableau Public](https://public.tableau.com/app/profile/.24261540/viz/FutureConsumerStress-/sheet0) (게시된 화면에는 아직 '첫 화면'이 없고, 다시 게시한 뒤 반영)

## 1. CSV 내보내기

무료 Tableau Public은 PostgreSQL에 바로 붙지 못해서, mart 표를 CSV로 내보내 씁니다. 저장소 루트에서 한 줄씩 실행합니다.

```powershell
docker compose up -d
```

```powershell
.venv\Scripts\python -m future_stress.storage.bi_reader
```

```powershell
.venv\Scripts\python -m future_stress.ops.tableau_export --dataset 합성
```

- `tableau/data/synthetic/`에 표마다 CSV 한 개(8개)가 생깁니다. 원본은 `--dataset 원본` → `tableau/data/original/`.
- 내보내기 전에 아래 계산 필드와 같은 식을 파이썬으로 계산해 KPI 정답지(`mart_kpi_monthly`)와 맞춰 봅니다. 다르면 CSV를 쓰지 않고 다른 칸을 보여 줍니다.
- `tableau/data/`는 git에 올리지 않습니다.

> **Tableau Public에는 합성만 올립니다.** Public에 올린 통합 문서는 누구나 데이터까지 내려받을 수 있습니다. 원본 카드 결제 집계는 이 PC에서만 봅니다.

## 2. 통합 문서 열기, 데이터 연결

만들어 둔 통합 문서 `tableau/future_consumer_stress.twb`를 Tableau Desktop이나 Tableau Public에서 열면 됩니다. CSV는 .twb 기준 상대 경로(`data/synthetic/`)로 읽으므로, 1번에서 합성 CSV를 내보낸 뒤 그대로 열면 화면이 나옵니다. 원본 폴더(`data/original/`)는 읽지 않습니다.

.twb는 손으로 고치지 않고 생성 스크립트로 다시 만듭니다. 필드 이름을 바꿀 때 한 곳만 고치면 되고, 모든 식의 필드가 CSV 열로 풀리는지 검사할 수 있기 때문입니다.

```powershell
.venv\Scripts\python -m future_stress.ops.tableau_workbook
```

`--check`를 붙이면 파일을 쓰지 않고 CSV 머리글, 필드 참조만 맞춰 봅니다.

데이터 원본은 **셋으로 나눕니다.** 한 원본에 모두 이으면 지역, 상권, 진단 표 사이에 고리가 생기는데, Tableau 관계 모델은 나무 모양만 받습니다.

```text
결제   fct_card_spending_monthly ─┬─ dim_age_group    age_group = age_group
       (사실 표, 가운데)            ├─ dim_industry     industry_code = industry_code
                                  ├─ dim_month        base_month = base_month
                                  └─ dim_region       region_key = region_key

진단   fct_market_diagnosis ──────┬─ dim_analysis_area  analysis_area_key = analysis_area_key
                                  └─ dim_industry       industry_code = industry_code

폭포   change_waterfall           혼자 씀 (월 × 시도마다 다섯 단계)

mart_kpi_monthly                  정답지. 화면 숫자를 맞춰 볼 때만 씀 (통합 문서에는 넣지 않음)
```

- 조인이 아니라 관계(국수 모양 선)라서, 기준 표를 붙여도 결제 금액이 여러 번 더해지지 않습니다.
- 기준월, 시도는 **매개 변수**로 고릅니다. 필터와 달리 결제, 폭포 두 원본에 한 번에 걸리고 늘 하나만 고르게 됩니다. 처음 값은 2026-05, 서울특별시입니다.
- 사실 표 두 개는 단위가 달라(월 × 연령 × 성별 / 상권) 서로 잇지 않습니다. 상권 상세 화면에서는 산점도의 점을 누르면 `analysis_area_key`, `industry_code`로 상권 정보, 연령대 구성 시트를 거르는 필터 동작을 씁니다.
- `base_month`는 숫자(예 202601)로 읽힙니다. 시간 축에는 `dim_month.month_start_date`(날짜)를 씁니다.

| 대시보드 (1200 × 800 고정) | 시트 |
|---|---|
| 첫 화면 (통합 문서를 열면 먼저 뜸) | 카드 이용금액, 카드 건당, 카드 전월 대비, 카드 60대 이상, 월별 추이, 유형별 건수, 착시성장 비율, 설명 문구, 기준월과 시도 선택 |
| 개요 | 카드 이용금액, 카드 건당, 카드 전월 대비, 카드 60대 이상, 월별 추이 |
| 변동 이유 | 폭포 전체, 폭포 원인 (지난달 금액을 0으로 놓고 원인만) |
| 미래 소비기반 | 진단 산점도, 유형별 건수, 착시성장 비율 |
| 상권 상세 | 진단 산점도 → 상권 정보, 연령대 구성 |

## 3. 계산 필드

[KPI 정의서](../docs/metrics.md)의 지표를 그대로 옮긴 것입니다. **비율은 늘 합계를 먼저 구하고 나눕니다** (칸별 비율을 평균 내지 않음).

| 이름 | 식 | 서식 | 메모 |
|---|---|---|---|
| 이용금액 | `SUM([amount])` | 숫자 `#,##0` | 개인 결제만 |
| 이용금액 (억 원) | `[이용금액] / 100000000` | 숫자 `#,##0"억"` | 월별 추이 축. 원 단위는 13자리라 읽기 어려움 |
| 이용건수 | `SUM([payment_count])` | 숫자 `#,##0` | 사람 수가 아님 |
| 건당 이용금액 | `SUM([amount]) / SUM([payment_count])` | 숫자 `#,##0` | 객단가라고 부르지 않음 |
| 지난달 이용금액 | `LOOKUP(SUM([amount]), -1)` | 숫자 `#,##0` | 표 계산. 월별 추이 툴팁에만 씀 |
| 전월 대비 증감률 | `SUM([amount]) / [지난달 이용금액] - 1` | 백분율 소수 2자리 | 첫 달은 비어 있음 |
| 60대 이상 비중 | `SUM(IF [is_future_customer] THEN [amount] END) / SUM([amount])` | 백분율 소수 2자리 | 미래 고객 = 60대 이상 |
| 연령대 비중 | `SUM([amount]) / TOTAL(SUM([amount]))` | 백분율 소수 1자리 | 표 계산. 다음 방향: `age_group` |
| 묶음 Future Stress | `SUM([stress_2040] * [industry_total_amount]) / SUM([industry_total_amount])` | 숫자 소수 2자리 | 큰 상권이 더 무겁게. 그냥 평균 내지 않음 |
| 분석 대상 수 | `SUM(IF [is_analysis_target] THEN 1 ELSE 0 END)` | 숫자 | 진단 표는 상권 한 줄씩. 원본 기준 176건 |
| 착시성장 비율 | `SUM(IF [market_type] = '착시성장형' THEN 1 ELSE 0 END) / SUM(IF [is_growing] THEN 1 ELSE 0 END)` | 백분율 소수 1자리 | 원본 기준 17 ÷ 26 = 65.4% |

KPI 카드는 기준월 매개 변수로 고른 달을 식 안에서 찾습니다(`선택 월 이용금액` 등). 한 달만 남기면 `LOOKUP`이 비기 때문에, 전월은 `month_order`(1, 2, 3 … 으로 이어지는 순서)에서 1을 빼 찾습니다. 202601 - 1 = 202600이 되는 문제도 피합니다.

**'지난달'의 함정.** `LOOKUP(…, -1)`은 달력상 전 달이 아니라 **화면에서 바로 앞 칸**을 봅니다. 어떤 달이 빠져 있으면 두 달 전과 비교하게 됩니다. 정답지(SQL)는 달력상 전 달이 없으면 비웁니다. 내보내기 단계에서 이 둘이 다르면 멈추므로, 내보내기가 통과했다면 지금 데이터에는 빠진 달이 없습니다.

## 4. 화면 구성 (지표 트리 순서)

| 페이지 | 질문 | 보여 줄 것 |
|---|---|---|
| 1. 개요 | 이번 달 숫자는? | KPI 카드(이용금액, 건당 이용금액, 전월 대비, 60대 이상 비중), 월별 추이 |
| 2. 변동 이유 | 많이 샀나, 비싸게 샀나, 누가 샀나 | 이용건수 × 건당 이용금액, 연령대 비중 변화, 시도 → 시군구 → 업종으로 내려가기 |
| 3. 미래 소비기반 | 지금 고객이 2040년에도 있나 | 4유형 건수, Stress × 성장률 산점도, 착시성장 비율 |
| 4. 상권 상세 | 이 상권은 왜 이 유형인가 | 선택한 상권의 연령대 구성, Stress, 전략 방향 |

### '2. 변동 이유' 폭포 차트

전월 대비 변화를 원인별로 나눈 CSV를 만듭니다. CSV 내보내기(1번)를 먼저 한 뒤 저장소 루트에서 실행합니다. DB를 띄우지 않았으면 끝에 `--source csv`를 붙입니다. ([설계 기록 24](../docs/notes/24_change_decomposition.md))

```powershell
.venv\Scripts\python -m future_stress.analysis.change_decomposition --dataset 합성
```

| 파일 (`tableau/data/synthetic/`) | 내용 | 쓰는 곳 |
|---|---|---|
| `change_waterfall.csv` | 월 × 시도마다 다섯 줄: 지난달, 건수 효과, 연령대 안, 연령 구성, 이번 달 | 폭포 차트 |
| `change_volume_price.csv` | 건수 효과, 건당 금액 효과, 하루 평균 전월 대비(`daily_change_pct`) (`level`: 시도, 시군구, 업종) | 시군구, 업종으로 내려가기 |
| `change_age_mix.csv` | 연령대 안 효과, 구성 효과 (`level` 같음) | 건당 이용금액 설명 |
| `change_contribution.csv` | `dimension`(시군구, 업종, 연령대)별 `member`의 변화와 기여율 | 어디에서 늘고 줄었나 |
| `change_contribution_summary.csv` | 늘린 곳 합계, 줄인 곳 합계, 곳 수 | 위 차트의 제목 숫자 |

폭포 차트 만들기 (`change_waterfall.csv`를 새 데이터 원본으로 연결):

1. 필터에 `base_month`, `province`를 두고 **하나씩만** 고릅니다.
2. 열에 `step_label` (정렬: `step_order`의 최솟값 오름차순), 행에 `SUM([bar_start])`.
3. 마크를 **Gantt 막대**로 바꾸고 크기에 `SUM([value])`, 색에 `SUM([value]) > 0`을 둡니다. 레이블은 `SUM([value])`.
4. 지난달, 이번 달 막대는 효과보다 수십 배 커서 효과가 작게 보입니다. 원인만 볼 때는 `step_order` 2 ~ 4로 거릅니다.

생성한 통합 문서는 축과 레이블을 읽기 쉽게 억 원으로 나눠 그립니다(`SUM([bar_start]) / 100000000`, 크기도 같은 단위). 막대 길이(크기)는 축과 단위가 같아야 하므로 둘 중 하나만 나누면 막대가 어긋납니다.

`change_volume_price`, `change_age_mix`를 쓸 때는 `level`을 하나만 고릅니다. 섞으면 두 번 더해집니다. 합성 데이터의 분해 결과는 화면 확인용이며 해석하지 않습니다.

## 5. 맞춰 보기

화면을 고친 뒤에는 한 번씩 확인합니다.

1. 달 하나, 시도 하나를 고르고 이용금액, 건당 이용금액, 전월 대비 증감률, 60대 이상 비중을 적습니다.
2. `mart_kpi_monthly.csv`에서 같은 달, 같은 시도 줄과 비교합니다. 증감률, 비중은 정답지에서 이미 × 100이 되어 있습니다.
3. 다르면 계산 필드가 틀린 것입니다 (SQL 쪽은 dbt 대사로 Silver와 맞춰 둠).

## 6. 파일 저장

- 통합 문서는 **`.twb`(텍스트, 데이터 없음)** 로 `tableau/`에 저장해 git에 올립니다. 변경 내역을 diff로 볼 수 있습니다. Tableau에서 고친 것을 저장하면 다음에 생성 스크립트를 돌릴 때 덮이므로, 오래 둘 변경은 생성 스크립트에 옮깁니다.
- `.twbx`(데이터를 묶은 패키지)는 git에 올리지 않습니다. Tableau Public에 올릴 때만 씁니다. 아래 7번처럼 도구로 만듭니다.

## 7. Tableau Public에 게시하기

게시는 로그인이 필요해서 사람이 직접 합니다. 올린 통합 문서는 누구나 데이터까지 내려받을 수 있으므로 합성 데이터만 담습니다. 먼저 게시한 화면: [Tableau Public](https://public.tableau.com/app/profile/.24261540/viz/FutureConsumerStress-/sheet0)

1. 합성 CSV를 내보내고(1번), 통합 문서를 다시 만듭니다(2번).
2. 업로드용 패키지를 만듭니다. `.twb`와 합성 CSV 8개만 묶고, 원본 폴더를 가리키면 멈춥니다. 결과는 `tableau/dist/future_consumer_stress.twbx`(git 제외).

```powershell
.venv\Scripts\python -m future_stress.ops.tableau_package
```

3. 만든 `.twbx`를 Tableau Desktop이나 Tableau Public에서 열어 '첫 화면'이 그려지는지 봅니다. 기준월 2026-05, 서울특별시에서 11,343억 원, 19,863원, +1.37%, 14.74%가 나와야 합니다.
4. 본인 Tableau Public 계정으로 로그인해 게시합니다. 이 PC의 Tableau 2026.3 Desktop에는 메뉴 `서버(S)` 아래에 `Tableau Public(T)` 항목이 있고, Tableau 도움말은 이 아래의 `Save to Tableau Public`(한글 이름은 화면에서 확인하지 못함)으로 저장하라고 안내합니다([Save Workbooks to Tableau Public](https://help.tableau.com/current/pro/desktop/en-gb/publish_workbooks_tableaupublic.htm)). 이 메뉴가 안 열리면 무료 Tableau Public 앱에서 `.twbx`를 열어 저장합니다(그 앱의 메뉴 이름은 확인하지 못함).
   - Tableau Public은 추출이 아닌 연결이 있으면 파일을 열지 않습니다(오류 3C242D89). 이 도구가 만든 `.twbx`는 CSV 연결 그대로라, 올리기 전에 데이터 원본 3개(결제, 진단, 폭포)를 각각 **데이터 → 원본 → 데이터 추출 → 설정 저장**으로 추출로 바꿉니다. 이어서 **파일 → 패키지 통합 문서 내보내기**로 다시 저장합니다.
   - 먼저 게시한 사람의 기록으로는, Desktop 무료 판은 Public 저장 메뉴가 꺼져 있어 Tableau Public 앱에서 `.twbx`를 열고 **파일 → Tableau Public에 다른 이름으로 저장**을 썼습니다.
5. 게시할 때 첫 화면 대시보드가 열리도록 합니다. 올린 뒤 `.twbx` 안 파일 목록에 원본 CSV가 없는지 확인하고, 캡처를 갱신합니다.

`.twbx`를 고쳐 쓰지 않습니다. 화면을 바꾸려면 생성 스크립트를 고쳐 `.twb`, `.twbx`를 다시 만듭니다.
