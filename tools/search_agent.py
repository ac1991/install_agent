import subprocess
import re
import json
from typing import Optional, Dict, List

class SearchAgent:
    """
    搜索干员：负责从多种渠道（Winget、Web）获取软件的真实安装信息。
    """
    
    def __init__(self):
        pass

    def _normalize_name(self, app_name: str) -> str:
        """拼写容错：去除指令词、重复字母、多余连字符。"""
        import re
        name = app_name.strip()
        for word in ["安装", "请", "帮我", "一下", "卸载", "配置"]:
            name = name.replace(word, "")
        name = name.strip()
        # 修复重复字母 (3+ → 2)
        name = re.sub(r'(.)\1{2,}', r'\1\1', name)
        # 多个连字符合一
        name = re.sub(r'-{2,}', '-', name)
        return name

    def _dedupe_name(self, name: str) -> str:
        """去重版本：连续重复字母缩为1个（用于生成搜索候选）。"""
        import re
        return re.sub(r'(.)\1+', r'\1', name)

    def search_app_info(self, app_name: str) -> Optional[Dict]:
        """综合搜索，支持拼写容错。"""
        normalized = self._normalize_name(app_name)
        deduped = self._dedupe_name(normalized)
        candidates = [app_name]
        if normalized not in candidates:
            candidates.append(normalized)
        if deduped not in candidates:
            print(f"  [搜索干员] 检测到可能拼写错误，尝试: '{deduped}'")
            candidates.append(deduped)

        for candidate in candidates:
            print(f"  [搜索干员] 正在寻找 '{candidate}' 的官方安装信息...")

            winget_info = self._search_via_winget(candidate)
            if winget_info:
                print(f"  [搜索干员] 从 Winget 成功获取到 '{candidate}' 的安装指引。")
                return {
                    "source": "winget",
                    "raw_info": winget_info
                }

            print(f"  [搜索干员] Winget 未找到 '{candidate}'，正在尝试 Web 搜索...")
            web_info = self._search_via_web(candidate)
            if web_info:
                print(f"  [搜索干员] 从 Web 搜索到了关于 '{candidate}' 的线索。")
                return {
                    "source": "web",
                    "raw_info": web_info
                }

        print(f"  [搜索干员] 未找到明确匹配，建议结合大模型先验知识。")
        return None

    def _search_via_web(self, app_name: str) -> Optional[str]:
        """
        简单的 Web 搜索，通过爬取 Bing 搜索结果摘要来获取背景信息。
        """
        import urllib.request
        import urllib.parse
        
        query = f"{app_name} 软件 官网 下载"
        url = 'https://cn.bing.com/search?q=' + urllib.parse.quote(query)
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'})
        try:
            html = urllib.request.urlopen(req, timeout=10).read().decode('utf-8')
            # 简单正则提取段落摘要
            snippets = re.findall(r'<p[^>]*>(.*?)</p>', html)
            # 清洗 html 标签
            snippets = [re.sub(r'<[^>]+>', '', s) for s in snippets]
            # 过滤掉太短的无用信息
            snippets = [s for s in snippets if len(s) > 20]
            
            if not snippets:
                return None
                
            # 将前 5 条结果合并作为上下文
            result_text = "\n".join(f"- {s}" for s in snippets[:5])
            return f"Web搜索关键词: {query}\n相关搜索摘要:\n{result_text}"
        except Exception as e:
            print(f"  [搜索干员] Web 检索异常: {e}")
            return None

    def _search_via_winget(self, app_name: str) -> Optional[str]:
        """
        通过 winget search 和 winget show 获取详细的软件清单信息。
        """
        try:
            # 清洗查询词，去除常见的动词，提高搜索准确率
            clean_query = app_name.replace("帮我", "").replace("安装", "").replace("请", "").replace("一下", "").strip()
            if not clean_query:
                return None
                
            # 先 search 找到最精确的 ID
            search_res = subprocess.run(
                ["winget", "search", clean_query, "--accept-source-agreements"], 
                capture_output=True, 
                timeout=15
            )
            search_output = search_res.stdout.decode('utf-8', errors='ignore')
            
            # 如果 winget search 抛出参数错误，直接返回 None，让后续流程接管
            if "在未预期的情况下找到位置参数" in search_output or "找不到与输入条件匹配的程序包" in search_output:
                return None
            
            # 提取第一行的 ID (通常是最匹配的)
            lines = [l for l in search_output.split('\n') if l.strip() and not l.startswith('---') and 'ID' not in l]
            if not lines:
                return None
            
            # 更好的做法是直接用 app_name 进行 winget show
            show_res = subprocess.run(
                ["winget", "show", clean_query, "--accept-source-agreements"], 
                capture_output=True, 
                timeout=15
            )
            show_output = show_res.stdout.decode('utf-8', errors='ignore')
            
            if "未找到" in show_output or "No package found" in show_output or "找不到与输入条件匹配的程序包" in show_output:
                return None
                
            return show_output
        except Exception as e:
            print(f"  [搜索干员] Winget 检索异常: {e}")
            return None
