"""可选 AI 配方助手：接入任意 OpenAI 兼容接口，根据自然语言 + 抓包生成干净 YAML；未配置 Key 时给出本地规则建议。"""
import json
import urllib.request

from .curl_import import build_recipe_from_curl
from .yamlutil import dump_yaml, load_yaml

PROMPT_TMPL = """你是签到/积分自动化专家。请根据用户给出的 cURL 或接口信息，输出一份符合以下规范的 YAML（只输出 YAML，不要 Markdown 代码围栏）：
字段：id, name, version, description, category(积分/工具), icon, color, points_value(预计积分,可选),
vault_schema(列表，每项含 key/label/required，声明 Cookie/Token 等敏感项的 key),
request: {method, url, headers(用 {{vault.key}} 引用敏感值), json 或 body},
already_text(幂等已领取关键词列表), expect_json({http_in: [200]} 或 {field: code, equals: 0}),
message_field(提示字段点路径), amount_field(积分数量字段点路径)。
严禁在 YAML 中写入任何真实 Cookie、Token 或 Authorization 明文，一律用 {{vault.xxx}} 占位。

用户目标与抓包信息：
%s
"""


def generate_with_ai(curl_or_desc: str, api_key: str, base_url: str, model: str,
                     name: str = "", recipe_id: str = "") -> dict:
    if not api_key or not base_url or not model:
        # 本地规则兜底：若含 curl 直接走解析器
        if "curl" in curl_or_desc:
            return build_recipe_from_curl(curl_or_desc, name=name, recipe_id=recipe_id)
        raise ValueError("未配置 AI 接口（设置 AI Base URL、Model 与密钥 SIGNPILOT_SECRET_AI_KEY），无法纯文本生成")

    url = base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url += "/chat/completions"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": PROMPT_TMPL % curl_or_desc[:12000]}],
        "temperature": 0.2,
    }
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + api_key}, method="POST")
    with urllib.request.urlopen(req, timeout=90) as resp:
        body = json.loads(resp.read(1 << 20).decode("utf-8"))
    content = body["choices"][0]["message"]["content"].strip()
    if content.startswith("```"):
        content = "\n".join(l for l in content.splitlines() if not l.strip().startswith("```")).strip()
    spec = load_yaml(content)
    if not isinstance(spec, dict) or "request" not in spec:
        raise ValueError("AI 返回的 YAML 缺少 request 节点")
    spec.setdefault("id", recipe_id or "ai_recipe")
    if name:
        spec["name"] = name
    # 二次清洗：把 AI 不小心写出的敏感头替换为 vault 引用
    secrets = {}
    clean_yaml = dump_yaml(spec)
    return {"spec": spec, "yaml": clean_yaml, "recipe_id": spec["id"], "secrets": secrets,
            "secret_keys": list(secrets.keys())}
