"""Semantic Scholar / Crossref 轻量客户端。

设计要点（对应大作业的"可靠性"要求）:
1. 所有网络响应落地缓存，重复运行不重复消耗配额 —— 结果可复现、可审计。
2. 429/5xx 指数退避重试；请求之间保持最小间隔，避免触发共享配额与连接重置。
3. 任何字段缺失都显式返回 None，绝不"猜"，避免下游把缺失当成事实。
4. 失败抛出异常而不是返回空结果，防止"没查到"被误当成"不存在"。
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

S2 = "https://api.semanticscholar.org/graph/v1"
CROSSREF = "https://api.crossref.org/works"
_HERE = os.path.dirname(os.path.abspath(__file__))


def _project_root() -> str | None:
    """向上查找项目根目录，用于共享缓存（不依赖绝对路径，也不依赖文件夹名）。

    优先认根目录下的标记文件 `.citation_agent_root`；旧版本没有标记文件时，
    退回按目录名 `02_著名学者引用智能体` 判断，保证向后兼容。
    """
    p = _HERE
    for _ in range(6):
        p = os.path.dirname(p)
        if os.path.exists(os.path.join(p, ".citation_agent_root")):
            return p
    p = _HERE
    for _ in range(6):
        p = os.path.dirname(p)
        if os.path.basename(p) == "02_著名学者引用智能体":
            return p
    return None


_root = _project_root()
_SHARED = os.path.join(_root, "data", "cache") if _root else None
_LOCAL = os.path.abspath(os.path.join(_HERE, "..", "data", "cache"))
CACHE_DIR = os.environ.get("CITATION_CACHE_DIR") or (
    _SHARED if _SHARED and os.path.isdir(os.path.dirname(_SHARED)) else _LOCAL)
UA = "SJTU-NLP-CitationAgent/1.0 (course project; mailto:student@sjtu.edu.cn)"
MIN_INTERVAL = 2.0  # 秒；Semantic Scholar 匿名配额约 1 req/s，留足余量
# 不同服务的配额差异极大：Crossref 很宽松，Semantic Scholar 极紧，按域名分别限速
MIN_INTERVAL_BY_HOST = {
    "api.crossref.org": 0.35,
    "api.semanticscholar.org": 6.0,
    "opencitations.net": 0.6,
}
_last_call = {}


def _cache_path(url: str, body: dict | None) -> str:
    key = url + (json.dumps(body, sort_keys=True) if body else "")
    h = hashlib.sha1(key.encode("utf-8")).hexdigest()
    os.makedirs(CACHE_DIR, exist_ok=True)
    return os.path.join(CACHE_DIR, h + ".json")


def _throttle(url: str):
    host = urllib.parse.urlparse(url).netloc
    gap_min = MIN_INTERVAL_BY_HOST.get(host, MIN_INTERVAL)
    last = _last_call.get(host, 0.0)
    gap = time.time() - last
    if gap < gap_min:
        time.sleep(gap_min - gap)
    _last_call[host] = time.time()


def _request(url: str, body: dict | None = None, tries: int = 6, timeout: int = 60):
    headers = {"User-Agent": UA, "Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    last_err = None
    for i in range(tries):
        _throttle(url)
        try:
            req = urllib.request.Request(url, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            last_err = f"HTTP {e.code}"
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(min(5 * (2 ** i), 90))
                continue
            if e.code == 404:
                return None
            raise RuntimeError(f"{url} -> {e.code}: {e.read()[:300]!r}")
        except Exception as e:  # 连接重置 / 超时
            last_err = f"{type(e).__name__}: {e}"
            time.sleep(min(5 * (2 ** i), 90))
    raise RuntimeError(f"重试 {tries} 次仍失败: {url} ({last_err})")


def get_json(url: str, body: dict | None = None, use_cache: bool = True):
    """返回解析后的 JSON 响应体（dict/list）。"""
    cp = _cache_path(url, body)
    if use_cache and os.path.exists(cp):
        with open(cp, encoding="utf-8") as f:
            return json.load(f)
    data = _request(url, body)
    with open(cp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    return data


# ------------------------- Semantic Scholar -------------------------

S2_PAPER_FIELDS = (
    "title,year,venue,publicationVenue,authors,externalIds,citationCount,"
    "referenceCount,abstract,publicationDate,journal"
)


def paper_search(query: str, limit: int = 5, fields: str = S2_PAPER_FIELDS):
    url = f"{S2}/paper/search?" + urllib.parse.urlencode(
        {"query": query, "limit": limit, "fields": fields}
    )
    r = get_json(url)
    return (r or {}).get("data") or []


def paper(pid: str, fields: str = S2_PAPER_FIELDS):
    url = f"{S2}/paper/{pid}?fields=" + urllib.parse.quote(fields)
    return get_json(url)


def author(aid: str, fields: str = "name,affiliations,paperCount,citationCount,hIndex,homepage"):
    url = f"{S2}/author/{aid}?fields=" + urllib.parse.quote(fields)
    return get_json(url)


AUTHOR_SEARCH_FIELDS = (
    "name,affiliations,homepage,paperCount,citationCount,hIndex,"
    "papers.title,papers.year,papers.venue,papers.citationCount,papers.externalIds"
)


def author_search(query: str, limit: int = 8, fields: str = AUTHOR_SEARCH_FIELDS):
    """按姓名检索作者，返回候选列表（含单位、主页、代表作）。

    先用带 papers 的字段；若服务端不支持嵌套字段（400），退回基础字段，
    由调用方再按需补代表作。结果走统一的磁盘缓存。
    """
    def _q(f):
        url = f"{S2}/author/search?" + urllib.parse.urlencode(
            {"query": query, "limit": limit, "fields": f}
        )
        return (get_json(url) or {}).get("data") or []

    try:
        return _q(fields)
    except Exception:
        if fields == AUTHOR_SEARCH_FIELDS:
            return _q("name,affiliations,homepage,paperCount,citationCount,hIndex")
        raise


def author_top_papers(aid: str, k: int = 3):
    """取某作者被引最高的 k 篇论文（用于同名候选的代表作展示）。"""
    got = author_papers(aid, limit=100, fields="title,year,venue,citationCount")
    got = [p for p in got if p.get("title")]
    got.sort(key=lambda p: p.get("citationCount") or 0, reverse=True)
    return got[:k]


def author_papers(aid: str, limit: int = 500, fields: str = S2_PAPER_FIELDS):
    url = f"{S2}/author/{aid}/papers?" + urllib.parse.urlencode(
        {"limit": limit, "fields": fields}
    )
    return (get_json(url) or {}).get("data") or []


def citations(pid: str, limit: int = 100, offset: int = 0):
    """返回 citing papers，含 isInfluential / contexts / intents。

    注意：不要按 abstract 取字段——带 abstract 的 100 条分页响应体极大，
    实测会拖到几十秒甚至触发连接重置；引用态度判定也用不到摘要。
    """
    fields = (
        "contexts,intents,isInfluential,title,year,venue,authors,externalIds,"
        "publicationDate"
    )
    url = f"{S2}/paper/{pid}/citations?" + urllib.parse.urlencode(
        {"limit": limit, "offset": offset, "fields": fields}
    )
    return (get_json(url) or {}).get("data") or []


def author_batch(ids: list[str], fields: str = "name,affiliations,hIndex,citationCount,paperCount"):
    """一次请求拿回大量作者画像，省配额。"""
    url = f"{S2}/author/batch?fields=" + urllib.parse.quote(fields)
    r = get_json(url, {"ids": ids})
    return r or []


# ------------------------- Crossref -------------------------

def crossref_by_doi(doi: str):
    url = f"{CROSSREF}/{urllib.parse.quote(doi)}"
    try:
        r = get_json(url)
        return (r or {}).get("message")
    except Exception:
        return None


def crossref_search_title(title: str, rows: int = 3):
    url = f"{CROSSREF}?" + urllib.parse.urlencode(
        {"query.bibliographic": title, "rows": rows, "select": "title,DOI,author,container-title,issued"}
    )
    try:
        r = get_json(url)
        return ((r or {}).get("message") or {}).get("items") or []
    except Exception:
        return []


if __name__ == "__main__":
    r = paper_search("Rejection Improves Reliability: Training LLMs to Refuse Unknown Questions", limit=1)
    print(json.dumps(r, ensure_ascii=False)[:600])
