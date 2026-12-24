"""합성 CSV를 읽는 Tableau 통합 문서(`tableau/future_consumer_stress.twb`)를 만든다.

Tableau를 손으로 따라 만들지 않아도 되게, 데이터 원본, 계산 필드, 시트, 대시보드를
XML로 직접 써 둔다. 설계는 tableau/README.md와 설계 기록 23, 27에 있다.

    python -m future_stress.ops.tableau_workbook            # .twb 다시 만들기
    python -m future_stress.ops.tableau_workbook --check    # CSV 열 이름과 대조만

왜 손으로 쓴 XML인가
- .twb는 텍스트라 diff로 바뀐 곳을 볼 수 있다. 생성기를 두면 필드 이름을 바꿀 때
  한 곳만 고치면 되고, 모든 필드 참조가 CSV 열이나 계산 필드로 풀리는지 검사할 수 있다.
- 데이터 원본은 셋으로 나눈다. 결제 표, 지역, 상권, 진단 표, 업종을 한 원본에 이으면
  고리가 생기는데, Tableau 관계 모델은 나무 모양만 받는다.
- CSV 경로는 .twb 기준 상대 경로(data/synthetic)다. 원본 데이터 폴더는 쓰지 않는다.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

ROOT = Path(__file__).resolve().parents[3]
TABLEAU_DIR = ROOT / "tableau"
WORKBOOK_PATH = TABLEAU_DIR / "future_consumer_stress.twb"
DATA_DIR = "data/synthetic"  # .twb 기준 상대 경로. 공개용 합성 데이터만

# ---------------------------------------------------------------------------
# 표와 열. CSV가 git에 없어서(CI에서도 없음) 열 목록을 여기에 적어 두고,
# CSV가 있으면 check_against_csv()로 머리글과 대조한다.
# ---------------------------------------------------------------------------
TABLE_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "fct_card_spending_monthly": [
        ("base_month", "integer"), ("region_key", "string"), ("industry_code", "string"),
        ("age_group", "string"), ("sex", "string"), ("amount", "integer"), ("payment_count", "integer"),
    ],
    "dim_month": [
        ("base_month", "integer"), ("year", "integer"), ("month", "integer"), ("month_label", "string"),
        ("month_start_date", "date"), ("month_order", "integer"), ("is_in_analysis_window", "boolean"),
    ],
    "dim_region": [
        ("region_key", "string"), ("province", "string"), ("district", "string"), ("analysis_area", "string"),
        ("analysis_area_key", "string"), ("has_future_stress", "boolean"),
    ],
    "dim_industry": [("industry_code", "string"), ("industry_name", "string")],
    "dim_age_group": [("age_group", "string"), ("sort_order", "integer"), ("is_future_customer", "boolean")],
    "fct_market_diagnosis": [
        ("analysis_area_key", "string"), ("industry_code", "string"), ("main_age_group", "string"),
        ("main_age_share", "real"), ("industry_total_amount", "integer"), ("age_concentration", "real"),
        ("is_complete_6_months", "boolean"), ("avg_monthly_change", "real"),
        ("change_first_to_last_month", "real"), ("rising_months", "real"), ("stress_2035", "real"),
        ("stress_2040", "real"), ("is_analysis_target", "boolean"), ("is_growing", "boolean"),
        ("market_type", "string"), ("strategy", "string"),
    ],
    "dim_analysis_area": [
        ("analysis_area_key", "string"), ("province", "string"), ("analysis_area", "string"),
        ("has_future_stress", "boolean"),
    ],
    "change_waterfall": [
        ("base_month", "integer"), ("province", "string"), ("step_order", "integer"), ("step_label", "string"),
        ("value", "real"), ("bar_start", "real"), ("bar_end", "real"),
    ],
}

# 숫자처럼 생겼지만 더하면 안 되는 열은 차원으로 둔다
DIMENSION_NUMBERS = {"base_month", "year", "month", "month_order", "sort_order", "step_order"}

MONTHS = [202601, 202602, 202603, 202604, 202605, 202606]
PROVINCES = [
    "서울특별시", "부산광역시", "대구광역시", "인천광역시", "광주광역시", "대전광역시", "울산광역시",
    "세종특별자치시", "경기도", "강원특별자치도", "충청북도", "충청남도", "전북특별자치도", "전라남도",
    "경상북도", "경상남도", "제주특별자치도",
]

# 진단 산점도와 유형별 건수의 색. 원본과 합성에서 같은 유형이 같은 색이 되게 고정
MARKET_COLORS = {"착시성장형": "#d1495b", "구조취약형": "#ed8d3b", "회복기회형": "#4f9d69", "지속성장형": "#3f6fb5"}

FMT_WON = "n#,##0"
FMT_PCT2 = "p0.00%"
FMT_PCT1 = "p0.0%"
FMT_SIGNED_PCT2 = "p+0.00%;-0.00%;0.00%"
EOK = 100000000  # 1억. 원 단위 축은 숫자가 13자리라 읽기 어려워 억 원으로 나눠 그린다
FMT_EOK = 'n#,##0"억"'
FMT_SIGNED_EOK = 'n+#,##0.0"억";-#,##0.0"억";0"억"'


@dataclass
class Calc:
    name: str  # 내부 이름(ASCII). 식은 이 이름으로 서로를 부른다
    caption: str  # 화면에 보이는 한국어 이름
    formula: str
    datatype: str
    role: str = "measure"
    type: str = "quantitative"
    fmt: str | None = None


@dataclass
class Source:
    """Tableau 데이터 원본 하나. 첫 표가 가운데(사실 표), 나머지는 키 하나로 잇는다."""

    name: str
    caption: str
    tables: list[str]
    links: dict[str, str] = field(default_factory=dict)  # 붙이는 표 → 사실 표와 잇는 열
    calcs: list[Calc] = field(default_factory=list)

    def local_name(self, table: str, column: str) -> str:
        """열의 필드 이름. 앞 표 열과 이름이 겹치는 기준 표 열은 Tableau처럼 '(파일 이름)'을 붙인다."""
        if table == self.tables[0]:
            return column
        earlier = {c for t in self.tables[: self.tables.index(table)] for c, _ in TABLE_COLUMNS[t]}
        return f"{column} ({table}.csv)" if column in earlier else column

    def fields(self) -> dict[str, str]:
        """필드 이름 → 자료형 (CSV 열만)."""
        return {self.local_name(t, c): typ for t in self.tables for c, typ in TABLE_COLUMNS[t]}

    def calc(self, name: str) -> Calc:
        return next(c for c in self.calcs if c.name == name)


P_MONTH = "[Parameters].[Parameter 1]"  # 기준월
P_PROVINCE = "[Parameters].[Parameter 2]"  # 시도

PAY = Source(
    name="federated.payment",
    caption="결제",
    # 사실 표 다음 기준 표는 이름순. Tableau가 저장하는 순서와 다르면 열을 엉뚱한 표에서 찾는 오류가 남
    tables=["fct_card_spending_monthly", "dim_age_group", "dim_industry", "dim_month", "dim_region"],
    links={"dim_month": "base_month", "dim_region": "region_key", "dim_industry": "industry_code",
           "dim_age_group": "age_group"},
    calcs=[
        Calc("amount_sum", "이용금액", "SUM([amount])", "integer", fmt=FMT_WON),
        Calc("amount_eok", "이용금액 (억 원)", f"[amount_sum] / {EOK}", "real", fmt=FMT_EOK),
        Calc("count_sum", "이용건수", "SUM([payment_count])", "integer", fmt=FMT_WON),
        Calc("per_payment", "건당 이용금액", "SUM([amount]) / SUM([payment_count])", "real", fmt=FMT_WON),
        Calc("share_60_plus", "60대 이상 비중",
             "SUM(IF [is_future_customer] THEN [amount] END) / SUM([amount])", "real", fmt=FMT_PCT2),
        # 추이용. 화면에서 바로 앞 칸을 보는 표 계산이라 여러 달이 한 화면에 있을 때만 맞음
        Calc("prev_amount_trend", "지난달 이용금액 (추이용)", "LOOKUP([amount_sum], -1)", "integer", fmt=FMT_WON),
        Calc("mom_trend", "전월 대비 (추이용)", "[amount_sum] / [prev_amount_trend] - 1", "real",
             fmt=FMT_SIGNED_PCT2),
        # 카드용. 필터로 한 달만 남기면 LOOKUP이 비므로 매개 변수로 고른 달을 식 안에서 찾는다
        Calc("sel_amount", "선택 월 이용금액",
             f"SUM(IF [base_month] = {P_MONTH} THEN [amount] END)", "integer", fmt=FMT_WON),
        # 202601 - 1 = 202600이 되는 문제를 피하려고 1, 2, 3 … 으로 이어지는 month_order로 전월을 찾음
        Calc("sel_order", "선택 월 순서",
             f"{{ MAX(IF [base_month] = {P_MONTH} THEN [month_order] END) }}", "integer"),
        Calc("sel_prev_amount", "선택 전월 이용금액",
             "SUM(IF [month_order] = [sel_order] - 1 THEN [amount] END)", "integer", fmt=FMT_WON),
        Calc("sel_mom", "선택 월 전월 대비", "[sel_amount] / [sel_prev_amount] - 1", "real", fmt=FMT_SIGNED_PCT2),
        Calc("sel_count", "선택 월 이용건수",
             f"SUM(IF [base_month] = {P_MONTH} THEN [payment_count] END)", "integer", fmt=FMT_WON),
        Calc("sel_per_payment", "선택 월 건당 이용금액", "[sel_amount] / [sel_count]", "real",
             fmt='n#,##0"원"'),
        Calc("sel_share_60_plus", "선택 월 60대 이상 비중",
             f"SUM(IF [base_month] = {P_MONTH} AND [is_future_customer] THEN [amount] END) / [sel_amount]",
             "real", fmt=FMT_PCT2),
        Calc("sel_amount_eok", "선택 월 이용금액 (억 원)", "[sel_amount] / 100000000", "real",
             fmt='n#,##0"억 원"'),
        Calc("sel_mom_up", "선택 월 늘었나", "[sel_mom] > 0", "boolean", role="dimension", type="nominal"),
        Calc("age_share", "연령대 비중", "[amount_sum] / TOTAL([amount_sum])", "real", fmt=FMT_PCT1),
        # 시도는 매개 변수로 고른다. 결제, 폭포 두 원본에 한 번에 걸리고 늘 하나만 고르게 됨
        Calc("province_pick", "선택 시도", f"[province] = {P_PROVINCE}", "boolean", role="dimension",
             type="nominal"),
    ],
)

DIAG = Source(
    name="federated.diagnosis",
    caption="진단",
    tables=["fct_market_diagnosis", "dim_analysis_area", "dim_industry"],
    links={"dim_industry": "industry_code", "dim_analysis_area": "analysis_area_key"},
    calcs=[
        Calc("target_count", "분석 대상 수", "SUM(IF [is_analysis_target] THEN 1 ELSE 0 END)", "integer",
             fmt=FMT_WON),
        Calc("illusion_ratio", "착시성장 비율",
             "SUM(IF [market_type] = '착시성장형' THEN 1 ELSE 0 END) / SUM(IF [is_growing] THEN 1 ELSE 0 END)",
             "real", fmt=FMT_PCT1),
        # 표 칸에서 잘리지 않게 시도는 앞 두 글자만 (서울특별시 → 서울). 서울, 부산 모두 중구가 있어 시도는 남김
        Calc("area_name", "상권 이름",
             "LEFT([province], 2) + ' ' + [analysis_area] + ' ' + [industry_name]",
             "string",
             role="dimension", type="nominal"),
    ],
)

WATERFALL = Source(
    name="federated.waterfall",
    caption="폭포",
    tables=["change_waterfall"],
    calcs=[
        Calc("wf_pick", "선택 월과 시도", f"[base_month] = {P_MONTH} AND [province] = {P_PROVINCE}", "boolean",
             role="dimension", type="nominal"),
        Calc("wf_up", "늘림", "SUM([value]) > 0", "boolean", role="dimension", type="nominal"),
        # 원인만 볼 때 축이 0부터 시작하면 막대가 보이지 않으므로, 지난달 금액을 빼서 0 근처에서 그린다
        Calc("wf_rel_start", "지난달 대비 누적",
             f"(SUM([bar_start]) - MIN({{ FIXED [base_month], [province] : SUM(IF [step_order] = 1 THEN [value] END) }})) / {EOK}",
             "real", fmt=FMT_SIGNED_EOK),
        # 막대 길이(크기)는 축과 같은 단위여야 하므로 시작점, 길이 모두 억 원으로 나눈다
        Calc("wf_start_eok", "막대 시작 (억 원)", f"SUM([bar_start]) / {EOK}", "real", fmt=FMT_EOK),
        Calc("wf_value_eok", "변화 (억 원)", f"SUM([value]) / {EOK}", "real", fmt=FMT_SIGNED_EOK),
        Calc("wf_cause", "원인 단계", "[step_order] >= 2 AND [step_order] <= 4", "boolean", role="dimension",
             type="nominal"),
    ],
)

SOURCES = [PAY, DIAG, WATERFALL]
SOURCE_BUILD = "2026.3.0 (20263.26.1120.1648)"  # 이 파일을 열어 확인한 Tableau Desktop 버전
REMOTE_TYPES = {"string": 129, "integer": 20, "real": 5, "date": 7, "boolean": 11}
REF = re.compile(r"\[([^\[\]]+)\](?:\.\[([^\[\]]+)\])?")


def attrs(**kw) -> str:
    """XML 속성 문자열. 이름의 '__'는 ':'(user:ui-…), '_'는 '-'로 바꾼다."""
    parts = []
    for key, value in kw.items():
        if value is None:
            continue
        name = key.replace("__", ":").replace("_", "-")
        parts.append(f"{name}={quoteattr(str(value))}")
    return " ".join(parts)


def uid() -> str:
    # 내용이 같으면 같은 파일이 나오게, 무작위 대신 이름 기반 UUID를 쓴다
    uid.counter += 1
    return "{" + str(uuid.uuid5(uuid.NAMESPACE_URL, f"future_consumer_stress/{uid.counter}")).upper() + "}"


uid.counter = 0


# ---------------------------------------------------------------------------
# 데이터 원본
# ---------------------------------------------------------------------------
def column_role(name: str, datatype: str) -> tuple[str, str]:
    base = name.split(" (")[0]
    if datatype in ("string", "boolean"):
        return "dimension", "nominal"
    if datatype == "date" or base in DIMENSION_NUMBERS:
        return "dimension", "ordinal"
    return "measure", "quantitative"


def relation_xml(conn: str, table: str, indent: str) -> str:
    cols = "\n".join(
        f"{indent}    <column {attrs(datatype=typ, name=col, ordinal=i)} />"
        for i, (col, typ) in enumerate(TABLE_COLUMNS[table])
    )
    return (
        f"{indent}<relation {attrs(connection=conn, name=f'{table}.csv', table=f'[{table}#csv]', type='table')}>\n"
        f"{indent}  <columns {attrs(character_set='UTF-8', header='yes', locale='ko_KR', separator=',')}>\n"
        f"{cols}\n{indent}  </columns>\n{indent}</relation>"
    )


def calc_column_xml(c: Calc, indent: str) -> str:
    return (
        f"{indent}<column {attrs(caption=c.caption, datatype=c.datatype, default_format=c.fmt, name=f'[{c.name}]', role=c.role, type=c.type)}>\n"
        f"{indent}  <calculation {attrs(**{'class': 'tableau'}, formula=c.formula)} />\n"
        f"{indent}</column>"
    )


# 화면 축, 머리글에 보일 이름. 필드 이름(열 이름)은 그대로 두고 caption만 붙인다
CAPTIONS = {
    "month_start_date": "월", "step_label": "단계", "bar_start": "금액", "value": "변화",
    "market_type": "상권 유형", "avg_monthly_change": "월평균 증감률 (%)", "stress_2040": "Future Stress 2040",
    "age_group": "연령대", "strategy": "전략",
    "main_age_group": "주 연령대", "analysis_area_key": "상권", "industry_name": "업종",
    "is_future_customer": "60대 이상", "province": "시도",
}


def raw_column_xml(name: str, datatype: str, indent: str) -> str:
    role, typ = column_role(name, datatype)
    fmt = FMT_WON if name in ("amount", "payment_count", "value", "bar_start", "bar_end",
                              "industry_total_amount") else None
    if name in ("stress_2040", "stress_2035", "avg_monthly_change"):
        fmt = "n#,##0.0"
    return f"{indent}<column {attrs(caption=CAPTIONS.get(name), datatype=datatype, default_format=fmt, name=f'[{name}]', role=role, type=typ)} />"


def object_id(table: str) -> str:
    return f"{table}.csv_" + uuid.uuid5(uuid.NAMESPACE_URL, table).hex.upper()


def datasource_xml(src: Source) -> str:
    # 연결 이름이 늘 같으면 Tableau가 예전에 읽어 둔 열 정보(캐시)를 그대로 써서 고친 내용이 반영되지 않음.
    # 그래서 원본 XML 전체로 해시를 만들어, 내용이 조금이라도 바뀌면 연결 이름도 바뀌게 한다
    body = _datasource_body(src, "textscan.CONN")
    conn = "textscan." + hashlib.sha1(body.encode("utf-8")).hexdigest()[:28]
    return body.replace("textscan.CONN", conn)


def _datasource_body(src: Source, conn: str) -> str:
    i = "      "
    lines = [
        f"    <datasource {attrs(caption=src.caption, inline='true', name=src.name, version='18.1')}>",
        "      <connection class='federated'>",
        "        <named-connections>",
        f"          <named-connection {attrs(caption=src.caption, name=conn)}>",
        f"            <connection {attrs(**{'class': 'textscan'}, directory=DATA_DIR, filename=f'{src.tables[0]}.csv', password='', server='')} />",
        "          </named-connection>",
        "        </named-connections>",
    ]
    # Tableau 2026.3이 CSV 여러 개를 관계로 이어 저장한 모양을 그대로 따른다 (직접 저장해 비교함).
    # 예전 형식 relation(첫 표만)을 같이 적으면 Tableau가 열을 엉뚱한 표에서 찾는 오류가 났다
    if len(src.tables) == 1:
        lines.append(relation_xml(conn, src.tables[0], "        "))
    else:
        lines.append("        <relation type='collection'>")
        lines += [relation_xml(conn, t, "          ") for t in src.tables]
        lines.append("        </relation>")
    # 대응표는 Tableau가 저장하는 것처럼 필드 이름순으로 적는다
    lines.append("        <cols>")
    pairs = sorted((f"[{src.local_name(t, col)}]", f"[{t}.csv].[{col}]") for t in src.tables for col, _ in TABLE_COLUMNS[t])
    for key, value in pairs:
        lines.append(f"          <map {attrs(key=key, value=value)} />")
    lines.append("        </cols>")
    lines.append("        <metadata-records>")
    for t in src.tables:
        lines += [
            "          <metadata-record class='capability'>",
            "            <remote-name />",
            "            <remote-type>0</remote-type>",
            f"            <parent-name>{escape(f'[{t}.csv]')}</parent-name>",
            "            <remote-alias />",
            "            <aggregation>Count</aggregation>",
            "            <contains-null>true</contains-null>",
            "            <attributes>",
            "              <attribute datatype='string' name='character-set'>&quot;UTF-8&quot;</attribute>",
            "              <attribute datatype='string' name='collation'>&quot;ko&quot;</attribute>",
            "              <attribute datatype='string' name='field-delimiter'>&quot;,&quot;</attribute>",
            "              <attribute datatype='string' name='header-row'>&quot;true&quot;</attribute>",
            "              <attribute datatype='string' name='locale'>&quot;ko_KR&quot;</attribute>",
            "              <attribute datatype='string' name='single-char'>&quot;&quot;</attribute>",
            "            </attributes>",
            "          </metadata-record>",
        ]
    # ordinal은 원본 전체에서 이어지는 번호 (Tableau가 저장한 파일과 같음)
    ordinal = -1
    for t in src.tables:
        for col, typ in TABLE_COLUMNS[t]:
            ordinal += 1
            lines += [
                "          <metadata-record class='column'>",
                f"            <remote-name>{escape(col)}</remote-name>",
                f"            <remote-type>{REMOTE_TYPES[typ]}</remote-type>",
                f"            <local-name>{escape(f'[{src.local_name(t, col)}]')}</local-name>",
                f"            <parent-name>{escape(f'[{t}.csv]')}</parent-name>",
                f"            <remote-alias>{escape(col)}</remote-alias>",
                f"            <ordinal>{ordinal}</ordinal>",
                f"            <local-type>{typ}</local-type>",
                f"            <aggregation>{'Sum' if typ in ('integer', 'real') else 'Count'}</aggregation>",
                "            <contains-null>true</contains-null>",
                f"            <object-id>[{object_id(t)}]</object-id>",
                "          </metadata-record>",
            ]
    lines.append("        </metadata-records>")
    lines.append("      </connection>")
    lines.append("      <aliases enabled='yes' />")
    for t in sorted(src.tables, key=object_id):
        lines.append(f"      <column {attrs(caption=f'{t}.csv', datatype='table', name=f'[__tableau_internal_object_id__].[{object_id(t)}]', role='measure', type='quantitative')} />")
    for name, typ in src.fields().items():
        lines.append(raw_column_xml(name, typ, i))
    for c in src.calcs:
        lines.append(calc_column_xml(c, i))
    # 범주 색은 시트가 아니라 데이터 원본에 둔다. Tableau가 저장하는 자리이고, 시트에 두면 무시됨
    colors, color_insts = {}, {}
    for sh in SHEETS:
        if sh.src is src:
            for sp, mapping in sh.colors.items():
                col, deriv, name, typ = inst(src, sp)
                colors[name] = mapping
                color_insts[name] = (col, deriv, typ)
    # 색을 다는 필드는 원본 수준에서도 column-instance로 밝혀 둬야 색 규칙이 그 필드를 찾음
    for name, (col, deriv, typ) in color_insts.items():
        lines.append(f"      <column-instance {attrs(column=f'[{col}]', derivation=deriv, name=name, pivot='key', type=typ)} />")
    if colors:
        lines += ["      <style>", "        <style-rule element='mark'>"]
        for field_name, mapping in colors.items():
            lines.append(f"          <encoding {attrs(attr='color', field=field_name, type='palette')}>")
            for value, color in mapping.items():
                lines += [f"            <map {attrs(to=color)}>", f"              <bucket>{escape(value)}</bucket>",
                          "            </map>"]
            lines.append("          </encoding>")
        lines += ["        </style-rule>", "      </style>"]
    # 관계(국수 모양 선). 조인이 아니라서 기준 표를 붙여도 결제 금액이 여러 번 더해지지 않음
    lines.append("      <object-graph>")
    lines.append("        <objects>")
    for t in sorted(src.tables, key=object_id):
        lines.append(f"          <object {attrs(caption=f'{t}.csv', id=object_id(t))}>")
        lines.append("            <properties context=''>")
        lines.append(relation_xml(conn, t, "              "))
        lines.append("            </properties>")
        lines.append("          </object>")
    lines.append("        </objects>")
    if src.links:
        lines.append("        <relationships>")
        # 관계는 표 목록과 같은 순서(Tableau가 저장하는 순서)로 적는다
        for t in src.tables[1:]:
            key = src.links[t]
            lines += [
                "          <relationship>",
                "            <expression op='='>",
                f"              <expression {attrs(op=f'[{key}]')} />",
                f"              <expression {attrs(op=f'[{src.local_name(t, key)}]')} />",
                "            </expression>",
                f"            <first-end-point {attrs(object_id=object_id(src.tables[0]))} />",
                f"            <second-end-point {attrs(object_id=object_id(t))} />",
                "          </relationship>",
            ]
        lines.append("        </relationships>")
    lines.append("      </object-graph>")
    lines.append("    </datasource>")
    return "\n".join(lines)


def parameter_columns(indent: str) -> list[str]:
    month = [
        f"{indent}<column {attrs(caption='기준월', datatype='integer', default_format='n0', name='[Parameter 1]', param_domain_type='list', role='measure', type='quantitative', value='202605')}>",
        f"{indent}  <calculation class='tableau' formula='202605' />",
        f"{indent}  <members>",
        *[f"{indent}    <member {attrs(value=m)} />" for m in MONTHS],
        f"{indent}  </members>",
        f"{indent}</column>",
    ]
    province = [
        f"{indent}<column {attrs(caption='시도', datatype='string', name='[Parameter 2]', param_domain_type='list', role='measure', type='nominal', value=chr(34) + '서울특별시' + chr(34))}>",
        f"{indent}  <calculation {attrs(**{'class': 'tableau'}, formula=chr(34) + '서울특별시' + chr(34))} />",
        f"{indent}  <members>",
        *[f"{indent}    <member {attrs(value=chr(34) + p + chr(34))} />" for p in PROVINCES],
        f"{indent}  </members>",
        f"{indent}</column>",
    ]
    return month + province


def parameters_xml() -> str:
    return "\n".join([
        "    <datasource hasconnection='false' inline='true' name='Parameters' version='18.1'>",
        "      <aliases enabled='yes' />",
        *parameter_columns("      "),
        "    </datasource>",
    ])


# ---------------------------------------------------------------------------
# 시트
# ---------------------------------------------------------------------------
@dataclass
class Sheet:
    name: str
    src: Source
    title: str
    rows: list[str] = field(default_factory=list)  # 필드 인스턴스 표기 (아래 inst 참고)
    cols: list[str] = field(default_factory=list)
    mark: str = "Automatic"
    encodings: list[tuple[str, str]] = field(default_factory=list)  # (text|color|size|lod|tooltip, 인스턴스). 막대 레이블도 text
    filters: list[str] = field(default_factory=list)  # 참만 남길 부울 인스턴스
    sorts: list[tuple[str, str, str]] = field(default_factory=list)  # (정렬할 인스턴스, 방향, 기준 인스턴스)
    label: list[tuple[str, dict]] | None = None  # 맞춤 레이블 (글자 또는 인스턴스, 글꼴 속성)
    show_labels: bool = False
    widths: dict[str, int] = field(default_factory=dict)  # 행 머리글 인스턴스 → 칸 너비(px). 이름이 잘릴 때
    colors: dict[str, dict[str, str]] = field(default_factory=dict)  # 인스턴스 → 값 → 색
    zoom_rows: list[str] = field(default_factory=list)  # 세로축을 0부터 시작하지 않고 값 범위에 맞출 인스턴스


def inst(src: Source, spec: str) -> tuple[str, str, str, str]:
    """'sum:amount', 'none:province', 'usr:sel_amount', 'tmn:month_start_date', 'min:step_order' 같은
    짧은 표기를 (열, 파생, 인스턴스 이름, 형식)으로 바꾼다."""
    deriv, col = spec.split(":", 1)
    is_calc = any(c.name == col for c in src.calcs)
    if deriv == "usr":
        c = src.calc(col)
        kind = "nk" if c.type == "nominal" else "qk"
        return col, "User", f"[usr:{col}:{kind}]", "nominal" if kind == "nk" else "quantitative"
    if deriv == "none":
        dtype = src.calc(col).datatype if is_calc else src.fields()[col]
        if dtype in ("string", "boolean") or col in DIMENSION_NUMBERS:
            return col, "None", f"[none:{col}:nk]", "nominal"
        return col, "None", f"[none:{col}:qk]", "quantitative"
    if deriv == "attr":  # 툴팁에 넣는 차원. 그대로 넣으면 Tableau가 무효 필드로 본다
        return col, "Attribute", f"[attr:{col}:nk]", "nominal"
    names = {"sum": "Sum", "min": "Min", "max": "Max", "avg": "Avg", "tmn": "Month-Trunc"}
    if deriv == "tmn":
        return col, names[deriv], f"[tmn:{col}:qk]", "quantitative"
    return col, names[deriv], f"[{deriv}:{col}:qk]", "quantitative"


def calc_deps(src: Source, names: set[str]) -> set[str]:
    """계산 필드가 부르는 필드를 끝까지 따라가 모은다."""
    todo, seen = list(names), set()
    while todo:
        n = todo.pop()
        if n in seen:
            continue
        seen.add(n)
        if any(c.name == n for c in src.calcs):
            for a, b in REF.findall(src.calc(n).formula):
                if a != "Parameters":
                    todo.append(a)
    return seen


def uses_parameters(src: Source, names: set[str]) -> bool:
    return any("[Parameters]." in src.calc(n).formula for n in names if any(c.name == n for c in src.calcs))


def sheet_xml(s: Sheet) -> str:
    src, ds = s.src, s.src.name
    specs = s.rows + s.cols + [e for _, e in s.encodings] + s.filters + [x for srt in s.sorts for x in (srt[0], srt[2])]
    if s.label:
        specs += [part for part, _ in s.label if ":" in part and part.split(":")[0] in ("sum", "usr", "none", "min")]
    instances = {sp: inst(src, sp) for sp in dict.fromkeys(specs)}
    used = calc_deps(src, {col for col, *_ in instances.values()})
    q = lambda sp: f"[{ds}].{instances[sp][2]}"  # noqa: E731

    lines = [f"    <worksheet {attrs(name=s.name)}>", "      <layout-options>", "        <title>",
             "          <formatted-text>", f"            <run fontsize='12'>{escape(s.title)}</run>",
             "          </formatted-text>", "        </title>", "      </layout-options>", "      <table>",
             "        <view>", "          <datasources>",
             f"            <datasource {attrs(caption=src.caption, name=ds)} />"]
    params = uses_parameters(src, used)
    if params:
        lines.append("            <datasource name='Parameters' />")
    lines.append("          </datasources>")
    if params:
        lines.append("          <datasource-dependencies datasource='Parameters'>")
        lines += parameter_columns("            ")
        lines.append("          </datasource-dependencies>")
    lines.append(f"          <datasource-dependencies {attrs(datasource=ds)}>")
    fields = src.fields()
    for n in sorted(used):
        if n in fields:
            lines.append(raw_column_xml(n, fields[n], "            "))
        else:
            lines.append(calc_column_xml(src.calc(n), "            "))
    for sp, (col, deriv, name, typ) in instances.items():
        lines.append(f"            <column-instance {attrs(column=f'[{col}]', derivation=deriv, name=name, pivot='key', type=typ)} />")
    lines.append("          </datasource-dependencies>")
    for f in s.filters:
        lines += [
            f"          <filter {attrs(**{'class': 'categorical'}, column=q(f))}>",
            f"            <groupfilter {attrs(function='member', level=instances[f][2], member='true', user__ui_domain='database', user__ui_enumeration='inclusive', user__ui_marker='enumerate')} />",
            "          </filter>",
        ]
    for target, direction, using in s.sorts:
        lines.append(f"          <computed-sort {attrs(column=q(target), direction=direction, using=q(using))} />")
    if s.filters:
        lines.append("          <slices>")
        lines += [f"            <column>{escape(q(f))}</column>" for f in s.filters]
        lines.append("          </slices>")
    lines += ["          <aggregation value='true' />", "        </view>", "        <style>"]
    if s.zoom_rows:  # '0 포함'을 끈 축. Tableau가 저장하는 모양(domain-expand='false')을 따름
        lines.append("          <style-rule element='axis'>")
        lines += [f"            <encoding {attrs(attr='space', **{'class': '0'}, domain_expand='false', field=q(r), field_type='quantitative', scope='rows', type='space')} />"
                  for r in s.zoom_rows]
        lines.append("          </style-rule>")
    if s.widths:
        lines.append("          <style-rule element='header'>")
        lines += [f"            <format {attrs(attr='width', field=q(sp), value=str(px))} />" for sp, px in s.widths.items()]
        lines.append("          </style-rule>")
    lines += ["        </style>", "        <panes>", "          <pane selection-relaxation-option='selection-relaxation-allow'>",
              "            <view>", "              <breakdown value='auto' />", "            </view>",
              f"            <mark {attrs(**{'class': s.mark})} />"]
    if s.encodings:
        lines.append("            <encodings>")
        lines += [f"              <{kind} {attrs(column=q(sp))} />" for kind, sp in s.encodings]
        lines.append("            </encodings>")
    if s.label:
        lines += ["            <customized-label>", "              <formatted-text>"]
        for part, font in s.label:
            if part in instances:
                lines.append(f"                <run {attrs(**font)}><![CDATA[<{q(part)}>]]></run>")
            else:
                lines.append(f"                <run {attrs(**font)}>{escape(part)}</run>")
        lines += ["              </formatted-text>", "            </customized-label>"]
    if s.show_labels or s.label:
        lines += ["            <style>", "              <style-rule element='mark'>",
                  "                <format attr='mark-labels-show' value='true' />",
                  "                <format attr='mark-labels-cull' value='true' />",
                  "              </style-rule>", "            </style>"]
    lines += ["          </pane>", "        </panes>",
              f"        <rows>{escape(' / '.join(q(r) for r in s.rows))}</rows>" if s.rows else "        <rows />",
              f"        <cols>{escape(' / '.join(q(c) for c in s.cols))}</cols>" if s.cols else "        <cols />",
              "      </table>", f"      <simple-id uuid='{uid()}' />", "    </worksheet>"]
    return "\n".join(lines)


def card(name: str, title: str, value: str, extra_encodings=(), colors=None) -> Sheet:
    return Sheet(
        name=name, src=PAY, title=title, mark="Text",
        encodings=[("text", value), *extra_encodings],
        filters=["none:province_pick"],
        label=[(value, {"bold": "true", "fontsize": "24"})],
        colors=colors or {},
    )


SHEETS = [
    card("카드 이용금액", "이용금액", "usr:sel_amount_eok"),
    card("카드 건당", "건당 이용금액", "usr:sel_per_payment"),
    card("카드 전월 대비", "전월 대비", "usr:sel_mom", extra_encodings=[("color", "usr:sel_mom_up")],
         colors={"usr:sel_mom_up": {"true": "#3f6fb5", "false": "#d1495b"}}),
    card("카드 60대 이상", "60대 이상 비중", "usr:sel_share_60_plus"),
    Sheet(name="월별 추이", src=PAY, title="월별 이용금액", mark="Line",
          cols=["tmn:month_start_date"], rows=["usr:amount_eok"], zoom_rows=["usr:amount_eok"],
          encodings=[("tooltip", "usr:mom_trend")], filters=["none:province_pick"], show_labels=True),
    Sheet(name="폭포 전체", src=WATERFALL, title="전월 대비 변화 (전체)", mark="GanttBar",
          cols=["none:step_label"], rows=["usr:wf_start_eok"],
          encodings=[("size", "usr:wf_value_eok"), ("color", "usr:wf_up"), ("text", "usr:wf_value_eok")],
          filters=["none:wf_pick"], sorts=[("none:step_label", "ASC", "min:step_order")], show_labels=True,
          colors={"usr:wf_up": {"true": "#3f6fb5", "false": "#d1495b"}}),
    Sheet(name="폭포 원인", src=WATERFALL, title="전월 대비 변화 (원인만)", mark="GanttBar",
          cols=["none:step_label"], rows=["usr:wf_rel_start"],
          encodings=[("size", "usr:wf_value_eok"), ("color", "usr:wf_up"), ("text", "usr:wf_value_eok")],
          filters=["none:wf_pick", "none:wf_cause"], sorts=[("none:step_label", "ASC", "min:step_order")],
          show_labels=True, colors={"usr:wf_up": {"true": "#3f6fb5", "false": "#d1495b"}}),
    Sheet(name="진단 산점도", src=DIAG, title="성장률과 Future Stress 2040", mark="Circle",
          cols=["sum:avg_monthly_change"], rows=["sum:stress_2040"],
          encodings=[("color", "none:market_type"), ("lod", "none:analysis_area_key"), ("lod", "none:industry_code"),
                     ("tooltip", "attr:area_name"), ("tooltip", "attr:strategy"), ("tooltip", "attr:main_age_group")],
          filters=["none:is_analysis_target"],
          colors={"none:market_type": {f'"{k}"': v for k, v in MARKET_COLORS.items()}}),
    Sheet(name="유형별 건수", src=DIAG, title="유형별 상권 수", mark="Bar",
          rows=["none:market_type"], cols=["usr:target_count"],
          encodings=[("color", "none:market_type"), ("text", "usr:target_count")],
          filters=["none:is_analysis_target"], sorts=[("none:market_type", "DESC", "usr:target_count")],
          show_labels=True, colors={"none:market_type": {f'"{k}"': v for k, v in MARKET_COLORS.items()}}),
    Sheet(name="착시성장 비율", src=DIAG, title="성장 상권 중 착시성장형", mark="Text",
          encodings=[("text", "usr:illusion_ratio")], filters=["none:is_analysis_target"],
          label=[("usr:illusion_ratio", {"bold": "true", "fontsize": "24"})]),
    Sheet(name="연령대 구성", src=PAY, title="선택한 상권의 연령대 구성", mark="Bar",
          cols=["none:age_group"], rows=["usr:age_share"],
          encodings=[("color", "none:is_future_customer"), ("text", "usr:age_share")],
          sorts=[("none:age_group", "ASC", "min:sort_order")], show_labels=True,
          colors={"none:is_future_customer": {"true": "#d1495b", "false": "#b5b5b5"}}),
    Sheet(name="상권 정보", src=DIAG, title="선택한 상권", mark="Text",
          rows=["none:area_name", "none:market_type", "none:strategy", "none:main_age_group"],
          filters=["none:is_analysis_target"], widths={"none:area_name": 150},
          encodings=[("text", "sum:stress_2040"), ("text", "sum:avg_monthly_change")],
          label=[("Stress ", {}), ("sum:stress_2040", {"bold": "true"}), ("  월평균 ", {}),
                 ("sum:avg_monthly_change", {"bold": "true"}), ("%", {})]),
]


# ---------------------------------------------------------------------------
# 대시보드 (고정 1200 × 800). 줄마다 (높이 비율, [(내용, 너비 비율)])
# 내용: 시트 이름, 'param:기준월', 'param:시도', 'text:제목 문장', 'note:설명 문장',
#       또는 [(내용, 높이 비율), …] 목록(칸 안에서 위아래로 쌓음)
# ---------------------------------------------------------------------------
DASHBOARDS = {
    # 링크를 연 사람이 처음 보는 화면. 제목, 읽는 법, 핵심 지표 넷, 월별 추이, 상권 유형을 한 장에 담음.
    # 첫 항목이라 통합 문서를 열면 이 화면이 먼저 뜬다
    "첫 화면": [
        (7, [("text:미래 소비기반 진단: 카드 소비 6개월 (합성 데이터)", 60), ("param:Parameter 1", 20),
             ("param:Parameter 2", 20)]),
        (9, [("note:실제 카드 데이터가 아니라 같은 구조로 만든 합성 데이터입니다. 위에서 기준월과 시도를 고르면 "
              "카드 숫자와 월별 추이가 바뀝니다. 60대 이상은 2040년에도 인구가 늘어나는 연령대(미래 고객)입니다. "
              "아래 오른쪽은 서울, 부산, 경기 상권을 네 유형으로 나눈 결과입니다.", 100)]),
        (17, [("카드 이용금액", 25), ("카드 건당", 25), ("카드 전월 대비", 25), ("카드 60대 이상", 25)]),
        (67, [("월별 추이", 55), ([("유형별 건수", 62), ("착시성장 비율", 38)], 45)]),
    ],
    "개요": [
        (8, [("text:이번 달 숫자는? (합성 데이터)", 60), ("param:Parameter 1", 20), ("param:Parameter 2", 20)]),
        (22, [("카드 이용금액", 25), ("카드 건당", 25), ("카드 전월 대비", 25), ("카드 60대 이상", 25)]),
        (70, [("월별 추이", 100)]),
    ],
    "변동 이유": [
        (8, [("text:많이 샀나, 비싸게 샀나, 누가 샀나 (합성 데이터)", 60), ("param:Parameter 1", 20),
             ("param:Parameter 2", 20)]),
        (92, [("폭포 전체", 50), ("폭포 원인", 50)]),
    ],
    "미래 소비기반": [
        (8, [("text:지금 고객이 2040년에도 있나 (합성 데이터)", 100)]),
        (92, [("진단 산점도", 62), ("유형별 건수", 23), ("착시성장 비율", 15)]),
    ],
    "상권 상세": [
        (8, [("text:점을 누르면 오른쪽에 그 상권이 나옵니다 (합성 데이터)", 100)]),
        (92, [("진단 산점도", 50), ("상권 정보", 50)]),
    ],
}
# '상권 상세'의 오른쪽은 위아래 둘로 나눔
DETAIL_RIGHT = [("상권 정보", 35), ("연령대 구성", 65)]


class Zones:
    def __init__(self):
        self.next_id = 3

    def new_id(self) -> int:
        self.next_id += 1
        return self.next_id

    def leaf(self, content: str, x: int, y: int, w: int, h: int, indent: str) -> list[str]:
        box = dict(h=h, id=self.new_id(), w=w, x=x, y=y)
        if content.startswith("text:"):
            return [f"{indent}<zone {attrs(**box, type_v2='text')}>", f"{indent}  <formatted-text>",
                    f"{indent}    <run fontsize='15' bold='true'>{escape(content[5:])}</run>",
                    f"{indent}  </formatted-text>", f"{indent}</zone>"]
        if content.startswith("note:"):  # 설명 문장. 제목보다 작고 굵지 않게
            return [f"{indent}<zone {attrs(**box, type_v2='text')}>", f"{indent}  <formatted-text>",
                    f"{indent}    <run fontsize='11'>{escape(content[5:])}</run>",
                    f"{indent}  </formatted-text>", f"{indent}</zone>"]
        if content.startswith("param:"):
            return [f"{indent}<zone {attrs(**box, mode='compact', param=f'[Parameters].[{content[6:]}]', type_v2='paramctrl')} />"]
        return [f"{indent}<zone {attrs(**box, name=content)}>",
                f"{indent}  <layout-cache type-h='scalable' type-w='scalable' />", f"{indent}</zone>"]

    def column(self, items, x, y, w, h, indent) -> list[str]:
        lines, cy = [], y
        for content, frac in items:
            ch = h * frac // 100
            lines += self.leaf(content, x, cy, w, ch, indent)
            cy += ch
        return lines


def dashboard_xml(name: str, layout) -> str:
    z = Zones()
    lines = [f"    <dashboard {attrs(name=name)}>",
             "      <layout-options>", "        <title>", "          <formatted-text>",
             f"            <run>{escape(name)}</run>", "          </formatted-text>", "        </title>",
             "      </layout-options>",
             "      <size maxheight='800' maxwidth='1200' minheight='800' minwidth='1200' />",
             "      <zones>",
             "        <zone h='100000' id='2' type-v2='layout-basic' w='100000' x='0' y='0'>"]
    # 흐름 컨테이너(layout-flow)에 넣으면 표 시트가 내용 높이만큼 자리를 가져가 비율이 깨진다.
    # 그래서 모든 칸을 바깥 layout-basic 안에 좌표(100000 = 전체)로 바로 놓는다
    y = 0
    for height, items in layout:
        h = 100000 * height // 100
        x = 0
        for content, width in items:
            w = 100000 * width // 100
            if isinstance(content, list):
                lines += z.column(content, x, y, w, h, "              ")
            elif name == "상권 상세" and content == "상권 정보":
                lines += z.column(DETAIL_RIGHT, x, y, w, h, "              ")
            else:
                lines += z.leaf(content, x, y, w, h, "              ")
            x += w
        y += h
    lines += ["        </zone>", "      </zones>", f"      <simple-id uuid='{uid()}' />",
              "    </dashboard>"]
    return "\n".join(lines)


def action_xml() -> str:
    """'상권 상세'에서 산점도 점을 누르면 상권 정보, 연령대 구성이 그 상권으로 걸러진다.
    연령대 구성은 결제 원본이라 analysis_area_key, industry_code를 짝지어 준다."""
    dash = "상권 상세"
    targets = [(DIAG.name, "analysis_area_key"), (DIAG.name, "industry_code"),
               (PAY.name, "analysis_area_key"), (PAY.name, "industry_code")]
    parts = [f"%5B{ds}%5D.%5B{col}%5D~s0=<[{DIAG.name}].[none:{col}:nk]~na>" for ds, col in targets]
    expr = f"tsl:{dash}?" + "&".join(parts)
    return "\n".join([
        "  <actions>",
        "    <action caption='상권 고르기' name='[Action1_SELECT_AREA]'>",
        "      <activation auto-clear='true' type='on-select' />",
        f"      <source {attrs(dashboard=dash, type='sheet', worksheet='진단 산점도')} />",
        f"      <link {attrs(caption='상권 고르기', delimiter=',', escape=chr(92), expression=expr, include_null='true', multi_select='true', url_escape='true')} />",
        "      <command command='tsc:tsl-filter'>",
        "        <param name='exclude' value='진단 산점도' />",
        "        <param name='special-fields' value='all' />",
        f"        <param {attrs(name='target', value=dash)} />",
        "        <param name='clear-behavior' value='exclude-all' />",
        "      </command>",
        "    </action>",
        "  </actions>",
    ])


def dashboard_sheets(name: str) -> list[str]:
    """대시보드에 놓인 시트 이름(정렬). 글, 매개변수 칸은 뺀다."""
    found = set()

    def walk(content):
        if isinstance(content, list):
            for c, _ in content:
                walk(c)
        elif not content.startswith(("text:", "note:", "param:")):
            found.add(content)
            if name == "상권 상세" and content == "상권 정보":
                found.update(c for c, _ in DETAIL_RIGHT)

    for _, items in DASHBOARDS[name]:
        for content, _ in items:
            walk(content)
    return sorted(found)


def windows_xml() -> str:
    # 대시보드 창에는 놓인 시트를 viewpoint로 적는다. 비워 두면 Tableau Desktop은 열지만
    # Tableau Public 앱은 '대시보드가 참조하는 시트에 시각적 표현이 없다'(2805CF18)며 열지 않는다.
    # 시트 창은 숨긴다(hidden). 게시한 화면의 탭에 대시보드 다섯 개만 보이게 하려고
    lines = ["  <windows source-height='30'>"]
    for i, name in enumerate(DASHBOARDS):
        maxed = " maximized='true'" if i == 0 else ""
        points = ["      <viewpoints>", *[f"        <viewpoint {attrs(name=s)} />" for s in dashboard_sheets(name)],
                  "      </viewpoints>"]
        lines += [f"    <window class='dashboard'{maxed} {attrs(name=name)}>", *points, "      <active id='-1' />",
                  f"      <simple-id uuid='{uid()}' />", "    </window>"]
    for s in SHEETS:
        lines += [f"    <window {attrs(**{'class': 'worksheet'}, hidden='true', name=s.name)}>", "      <cards>",
                  "        <edge name='left'>", "          <strip size='160'>",
                  "            <card type='pages' />", "            <card type='filters' />",
                  "            <card type='marks' />", "          </strip>", "        </edge>",
                  "      </cards>", f"      <simple-id uuid='{uid()}' />", "    </window>"]
    lines.append("  </windows>")
    return "\n".join(lines)


def build() -> str:
    uid.counter = 0
    parts = [
        "<?xml version='1.0' encoding='utf-8' ?>",
        "",
        "<!-- future_stress.ops.tableau_workbook 으로 만든 파일. 손으로 고치지 말고 생성기를 고친 뒤 다시 만듭니다 -->",
        f"<workbook source-build='{SOURCE_BUILD}' source-platform='win' version='18.1' xmlns:user='http://www.tableausoftware.com/xml/user'>",
        "  <document-format-change-manifest>",
        "    <_.fcp.ObjectModelEncapsulateLegacy.true...ObjectModelEncapsulateLegacy />",
        "    <_.fcp.ObjectModelTableType.true...ObjectModelTableType />",
        "    <_.fcp.SchemaViewerObjectModel.true...SchemaViewerObjectModel />",
        "    <SheetIdentifierTracking />",
        "    <SortTagCleanup />",
        "    <WindowsPersistSimpleIdentifiers />",
        "  </document-format-change-manifest>",
        "  <preferences>",
        "    <preference name='ui.encoding.shelf.height' value='24' />",
        "    <preference name='ui.shelf.height' value='26' />",
        "  </preferences>",
        "  <datasources>",
        parameters_xml(),
        *[datasource_xml(s) for s in SOURCES],
        "  </datasources>",
        action_xml(),
        "  <worksheets>",
        *[sheet_xml(s) for s in SHEETS],
        "  </worksheets>",
        "  <dashboards>",
        *[dashboard_xml(n, layout) for n, layout in DASHBOARDS.items()],
        "  </dashboards>",
        windows_xml(),
        "</workbook>",
        "",
    ]
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# 검사
# ---------------------------------------------------------------------------
def check_against_csv(data_dir: Path) -> list[str]:
    """적어 둔 열 목록이 CSV 머리글과 같은지. CSV가 없으면 빈 목록."""
    problems = []
    for table, columns in TABLE_COLUMNS.items():
        path = data_dir / f"{table}.csv"
        if not path.exists():
            continue
        with path.open(encoding="utf-8", newline="") as f:
            header = next(csv.reader(f))
        if header != [c for c, _ in columns]:
            problems.append(f"{table}: CSV {header} != 생성기 {[c for c, _ in columns]}")
    return problems


def unresolved_references() -> list[str]:
    """계산 필드 식의 [필드]가 모두 CSV 열, 계산 필드, 매개 변수로 풀리는지."""
    problems = []
    for src in SOURCES:
        known = set(src.fields()) | {c.name for c in src.calcs}
        for c in src.calcs:
            for a, b in REF.findall(c.formula):
                if a == "Parameters":
                    if b not in ("Parameter 1", "Parameter 2"):
                        problems.append(f"{src.caption}.{c.caption}: 모르는 매개 변수 {b}")
                elif a not in known:
                    problems.append(f"{src.caption}.{c.caption}: 모르는 필드 {a}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="파일을 쓰지 않고 CSV 열 이름과 필드 참조만 검사")
    args = parser.parse_args(argv)
    problems = unresolved_references() + check_against_csv(TABLEAU_DIR / DATA_DIR)
    for p in problems:
        print("문제:", p)
    if problems:
        return 1
    if not args.check:
        WORKBOOK_PATH.write_text(build(), encoding="utf-8", newline="\n")
        print(f"썼습니다: {WORKBOOK_PATH.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
