"""target.py —— 由 collect_target.py 自动生成（目标：王瑞）。"""

TARGET = {
    "name_cn": '王瑞',
    "name_en": 'Rui Wang',
    "affiliation": '上海交通大学 计算机学院（NLP/机器翻译）',
    "homepage": 'https://wangruinlp.github.io/',
    "orcid": '',
    "aliases": ['王瑞', 'Rui Wang', 'rui wang', 'ruiwang'],
    "entry_regex": r"""(王瑞|Rui\ Wang|rui\ wang|ruiwang)""",
    "family": 'wang',
    "given": 'rui',
    "time_range": [1990, 2027],
    "sources": ["Semantic Scholar", "Crossref", "OpenCitations", "开放获取全文"],
    "budget": "免费接口共享配额（S2 限速 6 秒/次）",
}

NAME_FILTER = TARGET["entry_regex"]
FAMILY = TARGET["family"]
GIVEN = TARGET["given"]
TIME_RANGE = TARGET["time_range"]
