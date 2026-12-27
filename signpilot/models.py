"""统一数据模型与状态定义。"""
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

CLAIMED = "CLAIMED"          # 本次新领取成功
ALREADY = "ALREADY"          # 今日已领取（幂等命中）
READY = "READY"              # 状态查询：今日待领取
DONE = "DONE"                # 非积分任务执行完成
UNAVAILABLE = "UNAVAILABLE"  # 无资格 / 活动未开放
FAILED = "FAILED"            # 执行失败
SKIPPED = "SKIPPED"          # 已跳过
RUNNING = "RUNNING"

OK_STATUSES = (CLAIMED, ALREADY, DONE, READY)
POINTS_STATUSES = (CLAIMED, ALREADY)


@dataclass
class TaskResult:
    status: str
    message: str = ""
    amount: Optional[int] = None
    verified: bool = False
    detail: str = ""
    duration_ms: int = 0
    extra: Dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status in OK_STATUSES

    def to_dict(self):
        return asdict(self)


@dataclass
class RecipeInfo:
    recipe_id: str
    name: str
    description: str
    category: str = "积分"
    icon: str = ""
    color: str = ""
    source: str = ""            # builtin-local / builtin-recipe / custom / legacy
    kind: str = "yaml"          # python / yaml
    version: str = "1.0"
    enabled: bool = True
    config_schema: List[Dict[str, Any]] = field(default_factory=list)
    vault_schema: List[Dict[str, Any]] = field(default_factory=list)  # 敏感字段只声明不存值
    points_value: Optional[int] = None
    last_status: str = ""
    last_message: str = ""
    last_amount: Optional[int] = None
    last_verified: bool = False
    last_run_at: str = ""
    doc: str = ""

    def to_dict(self):
        return asdict(self)
