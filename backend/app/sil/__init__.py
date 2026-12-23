"""软件在环（SIL）比赛演示模式。

SIL 用进程内的四服务拓扑状态机替换 Docker，用确定性的本地规则基线替换大模型，
其余链路（证据、图状态机、审批、白名单执行、独立复测、SQLite 审计、Vue 控制台）
与 REAL 模式完全共用。它服务的是「零依赖、可复现的现场演示」这一比赛要求，
不代表真实 Docker 或真实模型结果，所有工单与页面都必须标注 SIL。
"""

from app.sil.app import SIL_MODE, build_sil_factory, create_sil_app
from app.sil.providers import RuleBaselineDiagnosis, RuleBaselinePlanner
from app.sil.world import SIL_PROJECT, SimulatedWorld

__all__ = [
    "SIL_MODE",
    "SIL_PROJECT",
    "RuleBaselineDiagnosis",
    "RuleBaselinePlanner",
    "SimulatedWorld",
    "build_sil_factory",
    "create_sil_app",
]
