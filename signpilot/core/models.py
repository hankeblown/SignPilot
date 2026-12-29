"""领域模型与状态常量。"""
from dataclasses import asdict, dataclass, field
from typing import Any, Dict

CLAIMED = "CLAIMED"          # 新领取成功（真实到账或已声明断言）
ALREADY = "ALREADY"          # 今日已领取（幂等命中）
READY = "READY"              # 状态查询：今日待领取
DONE = "DONE"                # 非积分任务完成
FAILED = "FAILED"            # 执行失败
SKIPPED = "SKIPPED"          # 已跳过（缺少密钥/不支持等）
UNVERIFIED = "UNVERIFIED"    # 请求成功但没有可判定的成功断言
UNAVAILABLE = "UNAVAILABLE"  # 无资格 / 活动未开放
DUPLICATE = "DUPLICATE"      # 同日重复运行，未重复计入收益

OK_STATUSES = (CLAIMED, ALREADY, DONE, READY)
SUCCESS_STATUSES = (CLAIMED, ALREADY, DONE)
BUILTIN_REWARDS = {"trae_cn": "Trae CN", "qoder_cn": "Qoder CN", "workbuddy": "WorkBuddy"}

# 错误分类
E_AUTH = "AUTH_EXPIRED"
E_RATE = "RATE_LIMITED"
E_NETWORK = "NETWORK"
E_SCHEMA = "SCHEMA_CHANGED"
E_ASSERT = "ASSERTION_FAILED"
E_VERIFY = "VERIFY_FAILED"
E_POLICY = "POLICY_DENIED"
E_NO_ASSERT = "NO_ASSERTION"
E_REDIRECT = "REDIRECT_BLOCKED"
E_SERVER = "SERVER_ERROR"
E_UNSUPPORTED = "UNSUPPORTED"

ERROR_HINTS = {
    E_AUTH: "登录态可能已过期，请更新保险箱里的密钥后重试。",
    E_RATE: "触发限流，稍后重试，或降低并发/频率。",
    E_NETWORK: "网络不可达或超时，请检查网络与目标地址。",
    E_SCHEMA: "接口可能已升级或变更，可运行 `signpilot heal <id>` 生成候选修复。",
    E_ASSERT: "响应不符合成功断言，请检查断言规则或接口返回。",
    E_VERIFY: "领取请求已发送但二次核验未通过，请检查核验接口或稍后查询状态。",
    E_POLICY: "被安全策略拒绝，请检查能力的域名、方法、密钥或 runtime 声明。",
    E_NO_ASSERT: "能力未声明成功断言，系统拒绝判定成功；请补充 assert.success。",
    E_REDIRECT: "目标返回重定向，已拒绝跟随以防密钥外泄。",
    E_SERVER: "目标服务端异常，稍后重试。",
    E_UNSUPPORTED: "当前执行器不支持该能力类型。",
}


@dataclass
class Result:
    status: str
    message: str = ""
    amount_real: int = 0
    amount_estimated: int = 0
    verified: bool = False
    error_code: str = ""
    detail: str = ""
    duration_ms: int = 0
    extra: Dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status in OK_STATUSES

    def to_dict(self) -> dict:
        return asdict(self)
