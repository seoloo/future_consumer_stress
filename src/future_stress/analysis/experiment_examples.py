"""분석 메모에 싣는 검정력 곡선 그림과 배정, 균형 예시 표를 만듭니다. (기록: docs/notes/25_experiment_design.md)

왜 합성 데이터만 읽나요?
    공개 문서에는 원본의 큰 집계 요약(MDE %, 필요한 상권 수, 분산 감소율)만 싣고, 그림과 상권 단위 예시는 합성으로 만듭니다.
    원본 폴더를 고르는 옵션을 아예 두지 않아서, 잘못 실행해도 원본 수치가 문서에 들어가지 않습니다.
    그림 속 σ 도 합성 자료의 값이라, 원본보다 훨씬 작습니다 (합성은 예시용).

실행 (저장소 루트에서, tableau_export --dataset 합성 뒤)
    .venv\\Scripts\\python -m future_stress.analysis.experiment_examples
"""

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from .. import config  # noqa: E402
from ..ops import tableau_export  # noqa: E402
from . import experiment_design as ed  # noqa: E402

DATA_DIR = tableau_export.TABLEAU_DATA_DIR / tableau_export.DATASETS["합성"][1]
FIGURE_PATH = config.PROJECT_ROOT / "docs" / "insights" / "02_power_curve_synthetic.svg"

SIZES = [17, 49, 196, 400, 1371]                 # 합성 착시성장형은 49개, 분석 대상은 196개, 전체는 1,371개
COLORS = ["#e34948", "#d98a1c", "#2a78d6", "#2e9e6b", "#6b6a64"]


def power_curve_figure(sigma, strata, path=FIGURE_PATH):
    """상권 수별 검정력 곡선 (CUPED 추정량, 해석식). 가로: 진짜 효과 %, 세로: 찾아낼 확률."""
    effects = np.linspace(0.1, 15, 150)
    figure, axis = plt.subplots(figsize=(7.2, 4.2))
    for size, color in zip(SIZES, COLORS):
        curve = [ed.power(np.log1p(effect / 100), sigma, size, strata=strata, covariates=1) for effect in effects]
        axis.plot(effects, curve, color=color, linewidth=2, label=f"상권 {size:,}개")
    axis.axhline(ed.POWER, color="#8a8984", linestyle="--", linewidth=1)
    axis.text(14.8, ed.POWER + 0.015, "검정력 80%", ha="right", fontsize=9, color="#6b6a64")
    axis.set_xlabel("진짜 효과 (이용금액 증가 %)")
    axis.set_ylabel("찾아낼 확률")
    axis.set_title("합성 데이터: 상권 수별 검정력 (CUPED, α = 0.05)", loc="left", fontsize=11)
    axis.set_ylim(0, 1.02)
    axis.legend(frameon=False, fontsize=9, loc="lower right")
    axis.spines[["top", "right"]].set_visible(False)
    figure.tight_layout()
    figure.savefig(path, format="svg")
    plt.close(figure)
    return path


def main():
    installed = {font.name for font in font_manager.fontManager.ttflist}
    korean = [name for name in ("Malgun Gothic", "Apple SD Gothic Neo", "NanumGothic") if name in installed]
    plt.rcParams["font.family"] = [*korean, "DejaVu Sans"]           # 없는 글꼴 이름을 적으면 경고가 수백 줄 나옴
    plt.rcParams["svg.fonttype"] = "none"
    units = ed.unit_table(ed.read_csv_frames(DATA_DIR))
    pools = {name: ed.pool_units(units, name) for name in ed.POOLS}
    reference = ed.sigma_table(pools[ed.REFERENCE_POOL])
    print(f"그림: {power_curve_figure(reference['sigma']['cuped'], reference['n_strata'])}")

    pd.options.display.float_format = "{:.2f}".format
    pd.options.display.width = 140
    illusion = pools["착시성장형"]
    seed = ed.SEED
    treat = ed.assign(illusion, seed).reindex(illusion["unit_key"]).to_numpy()
    print(f"\n[예시 (합성) 배정: 착시성장형 {len(illusion)}개, 시드 {seed}]")
    print(illusion.assign(group=np.where(treat, "대상군", "대조군"))
          .groupby(["province", "group"]).size().unstack(fill_value=0).to_string())
    print(f"\n[예시 (합성) 시행 전 지표 균형]\n{ed.balance_table(illusion, treat).drop(columns='column').to_string(index=False)}")
    print("\n[예시 (합성) 대상군 상권 일부]\n"
          + illusion[treat][["province", "analysis_area_key", "industry_code"]].head(5).to_string(index=False))


if __name__ == "__main__":
    main()
