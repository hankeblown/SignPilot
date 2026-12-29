"""P2-01 / P2-03 文档定位、威胁模型、哈希校验、条件签名与“关于”版本链接。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import ROOT  # noqa: E402


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


class TestReleaseDocs(unittest.TestCase):
    def test_readme_positioning_wording_and_verification(self):
        readme = _read("README.md")
        # 面向开发者定位，不再宣称普通人打开即用
        self.assertIn("面向开发者的实验性工具，不面向普通用户", readme)
        self.assertNotIn("普通人打开即用", readme)
        # 沙箱与自愈措辞收紧
        self.assertIn("策略级能力沙箱（非 OS 级隔离）", readme)
        self.assertIn("有限自愈（同源候选路径探测，不改写断言）", readme)
        # 哈希校验与已知限制/威胁模型
        self.assertIn("Get-FileHash", readme)
        self.assertIn("certutil -hashfile", readme)
        self.assertIn("已知限制", readme)
        self.assertIn("同用户权限的恶意进程", readme)
        self.assertIn("截屏 / OCR", readme)
        self.assertIn("自动更新默认关闭", readme)
        self.assertIn("本机自签", readme)
        self.assertIn("SignPilot.exe.p7s", readme)
        self.assertIn("运行统计", readme)
        self.assertNotIn("无自动更新机制", readme)
        self.assertNotIn("未做代码签名", readme)
        self.assertIn("云端账本默认未验签降级", readme)
        self.assertIn("非 OS 级隔离", readme)
        # 审批流程文档已更新为人类口述 6 位确认码
        self.assertIn("approval_code", readme)
        self.assertNotIn("POST /api/approval/issue", readme)
        self.assertIn("Releases", readme)
        # 产品定位与 README 首页重构：AI 工具每日额度管理助手 + 诚实平台验证状态 + 首页信息顺序
        self.assertIn("AI 工具每日额度管理助手", readme)
        self.assertIn("它解决什么问题", readme)
        self.assertIn("真实使用效果", readme)
        self.assertIn("支持平台与验证状态", readme)
        self.assertIn("余额", readme)
        self.assertIn("数量待核对", readme)
        self.assertIn("下载 Windows 版", readme)
        self.assertIn("3 分钟体验", readme)
        self.assertIn("接入 AI 助手（MCP）", readme)
        self.assertIn("技术架构与文档", readme)
        self.assertIn("README.en.md", readme)
        self.assertNotIn("个人代理行动层", readme)
        en = _read("README.en.md")
        self.assertIn("daily rewards manager for AI tools", en)
        self.assertNotIn("Personal Agent Action Layer", en)

    def test_release_workflow_conditional_signing_and_about_version(self):
        release = _read(".github/workflows/release.yml")
        self.assertIn("azure/trusted-signing-action@v0.5.0", release)
        self.assertIn("AZURE_TENANT_ID", release)
        self.assertIn("Signing skipped notice", release)
        self.assertIn("跳过代码签名", release)
        self.assertIn("Get-FileHash", release)
        self.assertIn("steps.trusted.outcome == 'success'", release)
        self.assertIn("Get-AuthenticodeSignature", release)
        self.assertIn("verify_windows.ps1", _read("docs/WINDOWS_UPDATE.md"))
        html = _read("signpilot/web/index.html")
        self.assertIn("aboutVer", html)
        self.assertIn("https://github.com/hankeblown/SignPilot/releases", html)
        self.assertNotIn("window.__SP_TOKEN__", html)
        js = _read("signpilot/web/app.js")
        self.assertIn('credentials: "same-origin"', js)
        self.assertNotIn("navigator.clipboard.writeText(TOKEN", js)


if __name__ == "__main__":
    unittest.main()
