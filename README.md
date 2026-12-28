# 미래 소비기반 스트레스 테스트

[![CI](https://github.com/seoloo/future_consumer_stress/actions/workflows/ci.yml/badge.svg)](https://github.com/seoloo/future_consumer_stress/actions/workflows/ci.yml)

**대시보드 바로 보기: [Tableau Public](https://public.tableau.com/app/profile/.24261540/viz/FutureConsumerStress-/sheet0_1)** (합성 데이터)

"지금 매출이 늘고 있는 상권은 2040년에도 버틸까?"를 BC카드 결제 데이터와 장래인구로 진단하는 프로젝트입니다. 공모전에서 한 분석을 매달 같은 결과가 나오도록 다시 만들고, 그 위에서 지표가 왜 움직였는지와 지원 전략의 효과를 어떻게 잴지까지 이어서 봤습니다.

| 질문 | 답 | 자세히 |
|---|---|---|
| 지금 성장하는 상권은 미래에도 안전한가 | 아니었다. 성장 26건 중 17건이 미래에는 취약 | [분석 내용](docs/analysis.md) |
| 월별 이용금액은 왜 움직였나 | 2 ~ 4월은 달 길이 영향이 큼 | [분석 메모 01](docs/insights/01_monthly_change.md) |
| 지원 전략의 효과를 어떻게 잴까 | 상권 17개로는 약 11%보다 작은 효과는 찾기 어려움 | [분석 메모 02](docs/insights/02_experiment_design.md) |

## 1. 핵심 결과: 성장하는 상권 중 65.4%는 미래에 취약했다

서울, 부산, 경기에서 지역별 이용금액 상위 25% 상권 176건을 '지금 성장하는가 × 2040년 인구 변화에 취약한가'로 나눴습니다.

| 현재 성장 | 2040 Future Stress | 유형 | 건수 |
|---|---|---|---:|
| 성장 | 취약 | 착시성장형 | **17** |
| 성장 | 안정 | 지속성장형 | 9 |
| 비성장 | 취약 | 구조취약형 | 92 |
| 비성장 | 안정 | 회복기회형 | 58 |

- 지금 성장하는 26건 중 17건(**65.4%**)이 미래에는 취약한 '착시성장형'이었습니다. 65.4%는 고른 분석 대상 안의 비율이며 전체 상권의 비율이 아닙니다.
- 서울은 성장군의 Stress가 비성장군보다 뚜렷하게 낮았습니다(2040 중앙값 -9.46 vs -5.69, Mann-Whitney U p = 0.0014). 경기는 두 집단 모두 안정이었습니다.
- 그래서 현재 매출 성장만으로는 미래 소비기반의 안전성을 판단할 수 없고, 지역마다 따로 봐야 합니다.

![한눈에 보기 1/2](docs/diagrams/parts/01_overview_1.png)

![한눈에 보기 2/2](docs/diagrams/parts/01_overview_2.png)

공식, 판정 기준, 검증(외부유입 보정, 기준 바꿔 보기)은 [분석 내용](docs/analysis.md)에 있습니다.

## 2. 지표가 왜 움직였나: 달 길이를 빼면 달라 보인다

서울, 부산, 경기의 이용금액은 한 달 사이 -11%에서 +11%까지 움직였습니다. 건수 효과, 건당 금액 효과(연령대 안, 연령 구성)로 나눠 봤습니다.

- 서울 3월 +11.4%는 **하루 평균으로 +0.6%**입니다. 2월이 28일이라 2월은 줄고 3월은 늘어 보인 것입니다.
- 5월 상승과 6월 하락은 달 길이를 빼도 남고, 건수보다 건당 금액의 몫이 컸습니다.
- 연령 구성 효과는 세 시도 모두 0.4%p 이하였습니다. 건당 금액은 같은 연령대가 한 번에 쓰는 금액이 바뀌어서 움직였습니다.
- 이유(명절, 개학 등)는 이 데이터로 확인할 수 없는 추정입니다.

![합성 데이터: 서울 5월 이용금액 변화의 폭포 그림](docs/insights/01_waterfall_synthetic.svg)

그림은 **합성 데이터**로 분해 결과의 모양만 보여 줍니다. 원본의 큰 집계(시도 단위 %)는 [분석 메모 01](docs/insights/01_monthly_change.md)에 있습니다.

## 3. 효과를 어떻게 검증할까: 17개 상권으로는 부족하다

착시성장형 상권에 지원 전략을 시행한다면 효과를 어떻게 잴지, 아무 처치도 없던 2026년 1 ~ 6월 실제 변동으로 시행 전에 계산했습니다. 아무것도 하지 않아도 이용금액이 한 달에 ±10%쯤 움직이므로(달 길이, 계절), 시행 전후 비교가 아니라 같은 달의 대상군과 대조군을 비교하는 설계입니다.

| 상권 수 | 찾을 수 있는 최소 효과 (MDE) |
|---|---:|
| 착시성장형 17 | 약 10.7% |
| 분석 대상 176 | 약 3.0% |
| 전체 2,177 | 약 0.8% |

- 이용금액이 5% 늘었는지 80% 확률로 찾으려면 상권 65개, 2%라면 383개가 필요합니다.
- 17개 실험에서 '효과 없음'이 나오면 '효과 없음'이 아니라 '모른다'입니다.
- 분석은 이중차분 또는 CUPED로 합니다. 시행 후 수준만 비교하면 훨씬 많은 상권이 필요합니다([분석 메모 02](docs/insights/02_experiment_design.md) 표 2). 다만 CUPED가 이중차분보다 더 줄이는 분산은 주 지표에서 0.1%뿐입니다.
- MDE는 6개월 자료에서 잰 변동 기준이라 실제 실험에서는 달라질 수 있습니다.

원본 숫자는 큰 집계만 [분석 메모 02](docs/insights/02_experiment_design.md)에 실었습니다. 합성 데이터 그림과 상권 예시도 그 메모에 있고, 합성의 변동이 원본보다 훨씬 작아 MDE를 읽는 데는 쓰지 않습니다.

## 4. 권고

1. **성장만 보고 판단하지 않고, 성장과 Future Stress를 함께 지역별로 봅니다.** 서울은 성장군이 더 취약했고 경기는 아니었습니다.
2. **월별 화면에는 전월 대비 옆에 하루 평균 기준 증감을 함께 보여 줍니다.** 합계만 보면 2, 3월을 급락과 급등으로 읽게 됩니다.
3. **지원 전략의 효과는 같은 달의 대조군과 비교해서 잽니다.** 대상을 분석 대상 176개 이상으로 넓히고 이중차분이나 CUPED로 분석합니다. 17개 실험에서 '유의하지 않음'이 나오면 '효과 없음'이 아니라 '모른다'로 읽습니다.

## 5. 어떻게 만들었나

공모전 때는 노트북 3개(셀 555개)로 분석했고, 원본 8종이 파일마다 형식이 달랐으며 결과표 일부는 손으로 옮겨 다시 돌렸을 때 맞는지 확신하기 어려웠습니다. 그래서 원본 보관 → 정제 → 분석 → 검증 → 조회를 단계로 나누고, 매 단계에서 숫자를 맞춰 보게 다시 만들었습니다. 옮긴 뒤에도 제출한 발표자료의 핵심 숫자(176건, 4유형 17, 9, 92, 58, 지역별 검정)와 공모전 결과표 6개가 그대로 나옵니다.

![전체 흐름](docs/diagrams/parts/08_target_architecture_1.png)

원본은 Bronze(그대로 보관) → Silver(정제) → Gold(분석) 세 층을 거치고, 층 사이마다 건수와 금액을 맞춰 봅니다. dbt가 PostgreSQL에 silver, gold, mart를 만들고, Streamlit 대시보드는 gold를, Tableau용 CSV(`tableau/`)는 mart를 읽습니다. Airflow가 매달 돌립니다. Tableau 화면은 Tableau Public에 올려 두었습니다([Tableau 화면](#tableau-화면)).

![메달리온 아키텍처](docs/diagrams/parts/07_medallion_1.png)

| 설계 | 왜 | 확인한 것 |
|---|---|---|
| **같은 결과를 SQL(dbt)과 파이썬으로 두 번 만들어 비교** | 규칙을 SQL로 옮기면서 결과가 바뀌지 않았다고 말하려면 직접 맞춰 봐야 함 | Silver 321,494칸, Gold 125,807칸 차이 0. 반올림 방식 차이(PostgreSQL vs 파이썬)까지 찾아 맞춤 |
| **다시 돌려도 같은 결과 (멱등)** | 매달 돌리고 지난달을 다시 돌려도 중복이 생기면 안 됨 | 원본 지문(SHA-256)이 같으면 '변경 없음', DB 적재는 트랜잭션으로 되돌림, 같은 달 원본은 늦게 온 파일로 통째 교체 |
| **원본 없이도 전체가 돎** | 원본은 공개할 수 없음 | 원본과 형식이 같은 합성 데이터로 테스트, CI, 대시보드 캡처 |
| **조용히 틀리지 않게** | 실패보다 '성공처럼 끝나는 틀린 결과'가 더 위험 | 층 사이 대사, dbt 테스트, 화면 안 맞춰 보기, 상태 점검 명령. 새 달 원본을 처리하지 못하고 성공으로 끝나던 배치를 찾아 고침 ([기록](docs/notes/21_monthly_batch.md)) |

일부러 쓰지 않은 기술도 있습니다. 결제 데이터가 24만 행이고 월 단위로 들어와 Spark, Kafka는 쓰지 않았습니다([13 앞으로 쓸 기술](docs/notes/13_planned.md)).

기술 구성: Python, pandas, SciPy / SeaweedFS (S3), PostgreSQL, Parquet / dbt / Airflow / Streamlit / pytest, GitHub Actions / Docker Compose.

### 대시보드

gold 스키마만 읽기 전용으로 읽어, 지역과 업종별 Stress와 4유형을 골라 봅니다(캡처는 합성 데이터라 숫자에 뜻이 없음).

| 지역, 업종 순위 (합성) | 한 건 자세히 (합성) |
|---|---|
| ![순위](docs/dashboard/02_ranking.png) | ![한 건 자세히](docs/dashboard/04_detail.png) |

### Tableau 화면

dbt mart를 CSV로 내보내 만든 Tableau 대시보드입니다. **[Tableau Public에서 보기](https://public.tableau.com/app/profile/.24261540/viz/FutureConsumerStress-/sheet0_1)** (합성 데이터라 숫자에 뜻이 없음). 만드는 법은 [Tableau 화면](tableau/README.md)에 있습니다.

링크를 열면 '첫 화면'이 먼저 나옵니다. 기준월과 시도를 고르면 카드와 월별 추이가 바뀌고, 아래 오른쪽은 상권 4유형 건수와 성장 상권 중 착시성장 비율입니다. 나머지 네 화면은 아래 캡처와 같습니다.

![Tableau 첫 화면 (합성)](docs/dashboard/tableau_first_screen.png)

| 개요 (합성) | 변동 이유 (합성) |
|---|---|
| ![개요](docs/tableau/01_overview.jpg) | ![변동 이유](docs/tableau/02_change.jpg) |

| 미래 소비기반 (합성) | 상권 상세 (합성) |
|---|---|
| ![미래 소비기반](docs/tableau/03_future.jpg) | ![상권 상세](docs/tableau/04_area.jpg) |

<details>
<summary><b>흐름도 더 보기</b>: 분석 단계, 검증, 데이터, 전략, 코드 구조, 웨어하우스, 기술 선택, 진행 과정</summary>

#### 03 분석 파이프라인: 대상을 고르고 판정하는 다섯 단계

서울은 241건 → 6개월이 다 있는 236건 → 서울 안 상위 25% 61건 → 지금 성장 9건입니다.

![분석 파이프라인 1/3](docs/diagrams/parts/03_pipeline_1.png)

![분석 파이프라인 2/3](docs/diagrams/parts/03_pipeline_2.png)

![분석 파이프라인 3/3](docs/diagrams/parts/03_pipeline_3.png)

#### 04 검증: 통계 검정, 기준 바꿔 보기, 방문객 보정

![검증 1/2](docs/diagrams/parts/04_validation_1.png)

![검증 2/2](docs/diagrams/parts/04_validation_2.png)

#### 10 데이터 웨어하우스: raw, ref, silver, gold 스키마

![데이터 웨어하우스 1/2](docs/diagrams/parts/10_warehouse_1.png)

![데이터 웨어하우스 2/2](docs/diagrams/parts/10_warehouse_2.png)

#### 00 목표, 기술 선택

![목표, 기술 선택 1/4](docs/diagrams/parts/00_goal_and_stack_1.png)

![목표, 기술 선택 2/4](docs/diagrams/parts/00_goal_and_stack_2.png)

![목표, 기술 선택 3/4](docs/diagrams/parts/00_goal_and_stack_3.png)

![목표, 기술 선택 4/4](docs/diagrams/parts/00_goal_and_stack_4.png)

#### 09 진행 과정: 공모전 노트북(Phase 0)에서 자동화(Phase 1 ~ 4)까지

![로드맵 1/2](docs/diagrams/parts/09_roadmap_1.png)

![로드맵 2/2](docs/diagrams/parts/09_roadmap_2.png)

#### 02 데이터: 원본 8종의 까다로운 점과 처리 함수

![데이터 1/3](docs/diagrams/parts/02_data_1.png)

![데이터 2/3](docs/diagrams/parts/02_data_2.png)

![데이터 3/3](docs/diagrams/parts/02_data_3.png)

#### 05 전략: 방어형 고객, 고객 구성 최적화, 메뉴, 상품 전략 (방어형 고객 계산은 중간 분석 14건 기준)

![전략 1/3](docs/diagrams/parts/05_strategy_1.png)

![전략 2/3](docs/diagrams/parts/05_strategy_2.png)

![전략 3/3](docs/diagrams/parts/05_strategy_3.png)

#### 06 코드 구조: Phase 1 리팩토링 때의 모듈 지도와 테스트

![코드 구조 1/3](docs/diagrams/parts/06_code_structure_1.png)

![코드 구조 2/3](docs/diagrams/parts/06_code_structure_2.png)

![코드 구조 3/3](docs/diagrams/parts/06_code_structure_3.png)

#### 07 메달리온: 층별 표와 층 사이 대사

![메달리온 2/3](docs/diagrams/parts/07_medallion_2.png)

![메달리온 3/3](docs/diagrams/parts/07_medallion_3.png)

#### 08 아키텍처: 파이썬 함수 ↔ dbt 모델, Airflow 단계, 자동으로 확인하는 것

![아키텍처 2/3](docs/diagrams/parts/08_target_architecture_2.png)

![아키텍처 3/3](docs/diagrams/parts/08_target_architecture_3.png)

</details>

## 6. 직접 돌려 보기 (원본 없이)

```powershell
python -m venv .venv
```

```powershell
.venv\Scripts\python -m pip install -e ".[dev]"
```

```powershell
.venv\Scripts\python -m future_stress.pipeline --synthetic
```

```powershell
.venv\Scripts\python -m pytest -q
```

Docker 서비스, dbt, Airflow, 대시보드까지 돌리는 방법은 [시작하기](docs/getting_started.md), 매달 할 일은 [운영 매뉴얼](docs/operations.md)에 있습니다.

## 7. 문서 지도

| 문서 | 내용 |
|---|---|
| [분석 내용](docs/analysis.md) | 분석 질문, 공식, 4유형, 결과, 검증 |
| [분석 메모 01: 월별 변동 이유](docs/insights/01_monthly_change.md) | 건수 효과, 건당 금액 효과, 연령 구성 효과, 하루 평균 |
| [분석 메모 02: A/B 실험 설계](docs/insights/02_experiment_design.md) | MDE, 필요한 상권 수, CUPED, A/A |
| [SQL 분석 쿼리 모음](docs/sql_analyses.md) | 대시보드 숫자를 SQL로 다시 뽑아 정답지와 맞춰 보는 쿼리 6개 |
| [KPI 이상 탐지](docs/kpi_anomaly.md) | 같은 달 안에서 칸끼리 견줘 급등, 급락한 시군구 × 업종을 찾는 표 |
| [설계 기록](docs/notes/README.md) | 기술마다 왜 썼고 써 보니 무엇이 좋아졌는지, 부딪힌 문제 (30편) |
| [작업 일지](docs/notes/PROGRESS.md) | 날짜별로 한 일과 확인한 숫자 |
| [시작하기](docs/getting_started.md) | 설치, 실행, 저장소 구성 |
| [운영 매뉴얼](docs/operations.md) | 매달 할 일, 지난달 다시 돌리기, 실패했을 때 |
| [Tableau 화면](tableau/README.md) | CSV 내보내기, 화면 구성 |
| [데이터 사전, ERD](docs/warehouse/README.md) | DB의 표, 열, 계보 (자동 생성) |
| [KPI 정의서](docs/metrics.md) | 지표 이름, 계산식, 분모, 이 데이터로 잴 수 없는 것 |
| [데이터 출처](docs/data_sources.md) | 원본마다 제공처, 기간, 형식 |
| [흐름도](docs/diagrams/README.md) | 주제별 그림 11장(전체 한 장, 나눠 보기)과 진행 단계 |
| [리팩토링 노트](docs/refactoring_notes.md) | 노트북을 옮기며 찾은 문제 11가지 |
| [최종 제출 발표자료](contest/bc_card_future_consumer_stress.pptx) | 공모전 제출본 (14장) |

## 데이터 공개 범위

공모전에서 제공한 BC카드 원본과 상세 파생 데이터는 저장소에 넣지 않습니다. `contest/results/`에는 공모전 분석 과정에서 낸 집계 결과만 있습니다(외부유입 검증, 4유형 전략은 제출 발표자료에 실린 표이고, 나머지는 서울 전국 기준 중간 분석). 원본은 결제 10건 이하 칸을 빼고 제공되며, 새 원본도 이 기준을 지키는지 검사합니다. README의 그림과 캡처는 합성 데이터이며, 숫자 표는 공개 문서에 이미 실린 큰 집계만 옮겼습니다.
