"""target.py —— 调研目标配置（课程要求：输入需含"学者信息 + 消歧线索 + 调查范围"）。

课程文档要求系统必需输入包括：
  目标学者：姓名 + 个人主页 / ORCID / 所属机构 等消歧线索
  调查范围：时间区间、文献来源、代表作与候选引用文献的筛选规则、调用预算

把这些集中在配置文件里，既满足"输入可交代"，也让换人只改一处。
"""

TARGET = {
    # ---- 目标学者 ----
    "name_cn": "俞凯",
    "name_en": "Kai Yu",
    "affiliation": "Shanghai Jiao Tong University",
    "homepage": "https://x-lance.sjtu.edu.cn/~kaiyu/",
    "orcid": "",            # 未公开检索到本人 ORCID，留空则跳过 ORCID 比对（只用姓名+机构）
    "aliases": ["俞凯", "Kai Yu", "K. Yu"],

    # ---- 消歧/匹配规则 ----
    "entry_regex": r"Kai\s+Yu|俞凯",   # 官方清单里的条目过滤
    "family": "yu",
    "given": "kai",

    # ---- 调查范围 ----
    "time_range": [2000, 2026],   # 覆盖其最早的光学论文(2001)到最新成果
    "sources": ["Semantic Scholar", "Crossref", "OpenCitations", "开放获取全文"],
    "budget": "免费接口共享配额（S2 限速 6 秒/次；单篇代表作最多核查 8 篇引用）",
}

NAME_FILTER = TARGET["entry_regex"]
FAMILY = TARGET["family"]
GIVEN = TARGET["given"]
TIME_RANGE = TARGET["time_range"]
