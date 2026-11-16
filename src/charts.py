"""Point d'entrée de compatibilité vers src.ui.charts."""

from src.ui.charts import (
    PLOTLY_CONFIG,
    PLOTLY_PARETO_CONFIG,
    apply_aa_layout,
    build_cost_breakdown_chart,
    build_f1_vs_latency_chart,
    build_pareto_f1_cost_chart,
    build_prf1_grouped_chart,
    build_rg08_proofs_chart,
    build_scenario_heatmap_chart,
    build_tariff_history_chart,
    build_top_cost_bar_chart,
    build_top_f1_bar_chart,
    build_top_latency_bar_chart,
    export_all_report_figures,
    export_figure_png,
)

__all__ = [
    "PLOTLY_CONFIG",
    "PLOTLY_PARETO_CONFIG",
    "apply_aa_layout",
    "build_cost_breakdown_chart",
    "build_f1_vs_latency_chart",
    "build_pareto_f1_cost_chart",
    "build_prf1_grouped_chart",
    "build_rg08_proofs_chart",
    "build_scenario_heatmap_chart",
    "build_tariff_history_chart",
    "build_top_cost_bar_chart",
    "build_top_f1_bar_chart",
    "build_top_latency_bar_chart",
    "export_all_report_figures",
    "export_figure_png",
]
