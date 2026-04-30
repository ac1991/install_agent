import locale
import ctypes
from typing import Dict, Optional


def detect_system_lang() -> str:
    """检测系统语言，返回 'zh', 'en' 等短代码。"""
    try:
        lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        lang_map = {
            0x0804: "zh", 0x0004: "zh",
            0x0409: "en", 0x0809: "en", 0x0c09: "en", 0x1009: "en", 0x1409: "en",
            0x0411: "ja",
            0x0412: "ko",
            0x040c: "fr",
            0x0407: "de",
            0x0410: "it",
            0x0c0a: "es",
            0x0416: "pt",
            0x0419: "ru",
        }
        if lcid in lang_map:
            return lang_map[lcid]
    except Exception:
        pass

    try:
        sys_locale = locale.getdefaultlocale()[0] or ""
        if sys_locale.startswith("zh"):
            return "zh"
        if sys_locale.startswith("en"):
            return "en"
        if sys_locale.startswith("ja"):
            return "ja"
        return "en"
    except Exception:
        return "en"


# 常见软件官方文档映射
# 结构: { "app_name": { "lang": (title, url) } }
DOC_MAP: Dict[str, Dict[str, tuple]] = {
    "git": {
        "zh": ("Git 官方文档", "https://git-scm.com/book/zh/v2"),
        "en": ("Git Documentation", "https://git-scm.com/doc"),
    },
    "nodejs": {
        "zh": ("Node.js 官方文档", "https://nodejs.org/zh-cn/docs/"),
        "en": ("Node.js Documentation", "https://nodejs.org/en/docs/"),
    },
    "python": {
        "zh": ("Python 官方文档", "https://docs.python.org/zh-cn/3/"),
        "en": ("Python Documentation", "https://docs.python.org/3/"),
    },
    "python.python.3": {
        "zh": ("Python 官方文档", "https://docs.python.org/zh-cn/3/"),
        "en": ("Python Documentation", "https://docs.python.org/3/"),
    },
    "vscode": {
        "zh": ("VS Code 官方文档", "https://code.visualstudio.com/docs?lang=zh-cn"),
        "en": ("VS Code Documentation", "https://code.visualstudio.com/docs"),
    },
    "microsoft.visualstudiocode": {
        "zh": ("VS Code 官方文档", "https://code.visualstudio.com/docs?lang=zh-cn"),
        "en": ("VS Code Documentation", "https://code.visualstudio.com/docs"),
    },
    "openclaw": {
        "zh": ("OpenClaw 使用文档", "https://docs.openclaw.ai/zh"),
        "en": ("OpenClaw Documentation", "https://docs.openclaw.ai"),
    },
    "docker": {
        "zh": ("Docker 官方文档", "https://docs.docker.com/zh-cn/"),
        "en": ("Docker Documentation", "https://docs.docker.com/"),
    },
    "npm": {
        "zh": ("npm 官方文档", "https://docs.npmjs.com/"),
        "en": ("npm Documentation", "https://docs.npmjs.com/"),
    },
    "pip": {
        "zh": ("pip 官方文档", "https://pip.pypa.io/zh_CN/stable/"),
        "en": ("pip Documentation", "https://pip.pypa.io/en/stable/"),
    },
    "hermes-agent": {
        "zh": ("Hermes Agent GitHub (Nous Research)", "https://github.com/NousResearch/hermes-agent"),
        "en": ("Hermes Agent GitHub (Nous Research)", "https://github.com/NousResearch/hermes-agent"),
    },
    "hermes": {
        "zh": ("Hermes Agent GitHub (Nous Research)", "https://github.com/NousResearch/hermes-agent"),
        "en": ("Hermes Agent GitHub (Nous Research)", "https://github.com/NousResearch/hermes-agent"),
    },
}


def get_doc(app_name: str) -> Optional[str]:
    """根据应用名和系统语言返回官方文档信息。未命中返回 None。"""
    lang = detect_system_lang()
    app_lower = app_name.lower().strip()
    entry = DOC_MAP.get(app_lower)
    if not entry:
        return None
    title, url = entry.get(lang, next(iter(entry.values())))
    return f">>> [文档推荐] {title}: {url}"
