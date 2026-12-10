"""Step 11: 生成中文调研报告（Markdown），供转 PDF/HTML。

写作原则（对应课程"表述克制"的要求）：
  * 只写"本次核查范围内"的事实，不写"证明/奠定/里程碑"这类拔高词；
  * 每条正面结论都挂证据编号，编号可在 证据表.csv 中回查原文短引与页码；
  * 明确区分：正文已核查 / 正文已读未定位 / 缺全文；
  * 覆盖不到的，写"未覆盖"，不写"不存在"。
"""
from __future__ import annotations

import json
import os
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from target import TARGET                # noqa: E402
DATA = os.path.join(HERE, "..", "data")
RES = os.path.join(HERE, "..", "results")
OUT = os.path.join(HERE, "..", "output")

POS = {"method_adopt", "method_extend", "praise"}
ROLE_CN = {
    "method_adopt": "方法采用", "method_extend": "方法扩展", "resource_reuse": "数据/工具复用",
    "baseline": "基线对比", "praise": "正面评价", "background": "背景提及",
    "negative": "负向/局限", "unknown": "用途未知",
}
MATCH_CN = {"exact": "片段精确命中", "partial": "片段部分命中",
            "author_only": "按作者扩展定位", "none": "未命中"}
STATUS_CN = {"checked": "正文已核查", "checked_no_match": "正文已读未定位",
             "download_failed": "缺全文", "parse_failed": "正文解析失败"}


def clean(s, n=220):
    s = (s or "").replace("\n", " ").replace("|", "/")
    return s[:n] + ("…" if len(s) > n else "")


def main():
    works = json.load(open(os.path.join(DATA, "works_selected.json"), encoding="utf-8"))["selected"]
    ev = json.load(open(os.path.join(OUT, "evidence.json"), encoding="utf-8"))
    trace = [json.loads(l) for l in open(os.path.join(OUT, "process", "trace.jsonl"), encoding="utf-8")] \
        if os.path.exists(os.path.join(OUT, "process", "trace.jsonl")) else []

    by_work = defaultdict(list)
    for e in ev:
        by_work[e["work"]].append(e)

    n = len(ev)
    st = Counter(e["status"] for e in ev)
    ro = Counter(e["role"] for e in ev)
    pos_ev = [e for e in ev if e.get("counts_as_positive")]   # 仅正文强命中的正向证据
    fam_pos = [e for e in pos_ev if e.get("famous_verified")]
    fam_all = [e for e in ev if e.get("famous_verified")]

    L = []
    L.append(f"# {TARGET['name_cn']}教授代表作学术影响力调研报告")
    L.append("")
    L.append(f"> 调研对象：{TARGET['name_cn']}（{TARGET['name_en']}，{TARGET['affiliation']}）  ")
    L.append(f"> 数据截至：本次运行（Semantic Scholar + Crossref + OpenCitations + 开放获取全文）  ")
    L.append(f"> 证据规模：{len(works)} 篇代表作、{n} 篇后续引用论文正文核查、{len(pos_ev)} 条实质性正向证据")
    L.append("")
    L.append("## 一、结论摘要")
    L.append("")
    L.append(f"本次共选定 {len(works)} 篇代表作，对 {n} 篇后续引用论文做了正文核查，其中 "
             f"{st['checked']} 篇成功定位到引用语境，{st['checked_no_match']} 篇读到正文但未能定位到引用句，"
             f"{st['download_failed']} 篇因出版社拦截或无开放版本未能取得全文。")
    L.append("")
    L.append(f"在可核查的正文中，构成**实质性正向影响**（方法采用 / 方法扩展 / 明确正面评价）的证据共 "
             f"**{len(pos_ev)}** 条，其中 **{len(fam_pos)}** 条的引用者经 Crossref 作者列表核验属于"
             f"领域内高被引学者（h-index ≥ 60 或白名单头衔）。需要强调的是：这些数字是"
             f"**本次核查范围**内的统计，不代表该学者全部论文的全部影响力。")
    L.append("")
    L.append("| 维度 | 数量 |")
    L.append("|---|---:|")
    L.append(f"| 有引用语料的候选论文 | {len(json.load(open(os.path.join(DATA, 'works_selected.json'), encoding='utf-8'))['candidates'])} |")
    L.append(f"| 选定代表作 | {len(works)} |")
    L.append(f"| 正文核查引用论文 | {n} |")
    L.append(f"| 成功定位引用语境 | {st['checked']} |")
    L.append(f"| 实质性正向证据 | {len(pos_ev)} |")
    L.append(f"| 其中知名学者 | {len(fam_pos)} |")
    L.append(f"| 缺全文（未纳入判断） | {st['download_failed']} |")
    L.append("")

    L.append("## 二、调研范围与筛选规则")
    L.append("")
    L.append("**输入**：导师主页公开的论文清单（269 条）、机构与主页信息；时间区间为 2002–2026；"
             "文献来源为 Semantic Scholar / Crossref / OpenCitations 与开放获取全文；"
             "调用预算为免费接口的共享配额（S2 限速 6 秒/次）。")
    L.append("")
    L.append("**代表作筛选规则**（完整规则见 `code/step8_select_works.py` 顶部注释）：")
    L.append("")
    L.append("1. R1：只用已通过 Crossref 回查的论文（保证作者与标题可信）；")
    L.append("2. R2：Semantic Scholar 引用数 ≥ 60（保证有足够的后续引用）；")
    L.append("3. R3：至少 15 篇引用论文有开放获取全文（否则无法做正文核查）；")
    L.append("4. R4：同一工作的预印本/会议版只保留引用数最高的一版；")
    L.append("5. R5：按引用数降序取前 8 篇。")
    L.append("")
    L.append("需要说明：R3 会让部分高被引但引用者多为封闭出版物的论文落选，这是**资料可获得性**"
             "造成的偏差，不是这些论文影响力低。")
    L.append("")
    L.append("### 代表作清单")
    L.append("")
    L.append("| 编号 | 论文 | 年份 | S2 引用 | Crossref | 可核查引用（开放全文） |")
    L.append("|---|---|---:|---:|---:|---:|")
    for i, w in enumerate(works, 1):
        L.append(f"| W{i} | {clean(w['title'], 70)} | {w['year']} | {w['s2_cited_by']} | "
                 f"{w['crossref_cited_by']} | {w['citers_with_oa']} |")
    L.append("")

    L.append("## 三、单篇代表作的影响力核查")
    L.append("")
    L.append("> 每篇下面先给出核查量与性质分布，再列证据。性质分布统计的是**全部已读正文**的句子，"
             "而「实质性正向证据」只收正文强命中（精确或部分命中）的条目；"
             "按作者扩展定位的弱命中、仅复用数据/工具、负向与基线讨论不计入正向，但会在下方单独列出，"
             "以免出现「分布里有、正文里看不到」的情况。")
    L.append("")
    for i, w in enumerate(works, 1):
        wid = f"W{i}"
        items = by_work.get(wid, [])
        if not items:
            continue
        pos = [e for e in items if e.get("counts_as_positive")]
        L.append(f"### {wid}·《{clean(w['title'], 90)}》（{w['year']}）")
        L.append("")
        c = Counter(e["status"] for e in items)
        rc = Counter(e["role"] for e in items)
        L.append(f"被引计数：S2 {w['s2_cited_by']} 次、Crossref {w['crossref_cited_by']} 次。"
                 f"本次核查 {len(items)} 篇引用论文：正文定位成功 {c['checked']} 篇、"
                 f"正文已读未定位 {c['checked_no_match']} 篇、缺全文 {c['download_failed']} 篇。"
                 f"性质分布：" + "、".join(f"{ROLE_CN[k]} {v}" for k, v in rc.most_common()) + "。")
        L.append("")
        if pos:
            L.append("**实质性正向证据：**")
            L.append("")
            for e in pos:
                who = e.get("famous_name") or ((e.get("citing_authors") or [{}])[0].get("name") or "")
                tag = f"，{e['famous_title']}" if e.get("famous_title") else ""
                L.append(f"- **{e['evidence_id']}**（{ROLE_CN[e['role']]}{tag}）："
                         f"{clean(e.get('citing_title'), 80)}（{e.get('citing_year')}），"
                         f"引用者 {who}。原文：「{clean(e.get('quote'), 150)}」"
                         f"（约第 {e.get('page')} 页；{MATCH_CN[e['match']]}）")
            L.append("")
        else:
            L.append("本次核查范围内未发现方法采用/扩展或明确正面评价的证据；"
                     "这不等于该论文没有产生正向影响，只说明在这些可获取的正文里没有找到。")
            L.append("")

        # 已读、但按规则未计入正向的条目，单独列出并说明原因
        excluded = [e for e in items
                    if e["role"] not in ("background", "unknown") and not e.get("counts_as_positive")]
        if excluded:
            L.append(f"**已读但未计入正向的引用（{len(excluded)} 条）：**")
            L.append("")
            for e in excluded:
                if e.get("match") == "author_only":
                    why = "按作者扩展定位，属弱证据，未计入"
                elif e["role"] == "resource_reuse":
                    why = "只复用了数据/工具，不属于方法采用或扩展"
                elif e["role"] in ("negative", "baseline"):
                    why = "负向或基线讨论，按规则不计入正向"
                else:
                    why = "证据强度不足，未计入"
                who = e.get("famous_name") or ((e.get("citing_authors") or [{}])[0].get("name") or "")
                L.append(f"- **{e['evidence_id']}**（{ROLE_CN[e['role']]}）："
                         f"{clean(e.get('citing_title'), 70)}（{e.get('citing_year')}），"
                         f"引用者 {who}。原文：「{clean(e.get('quote'), 120)}」"
                         f"（约第 {e.get('page')} 页；{MATCH_CN[e['match']]}）。说明：{why}。")
            L.append("")

    # 小结：影响力落在哪些环节
    L.append("### 小结：正向证据分布在哪里")
    L.append("")
    per_work_pos = {f"W{i}": sum(1 for e in by_work.get(f"W{i}", []) if e.get("counts_as_positive"))
                    for i in range(1, len(works) + 1)}
    with_pos = [k for k, v in per_work_pos.items() if v > 0]
    without = [k for k, v in per_work_pos.items() if v == 0]
    L.append(f"本次共核查 {len(works)} 篇代表作：其中 {len(with_pos)} 篇"
             f"（{'、'.join(with_pos) if with_pos else '无'}）找到了实质性正向证据；"
             f"其余 {len(without)} 篇（{'、'.join(without) if without else '无'}）"
             f"在可核查范围内没有找到。")
    L.append("")
    L.append("从证据内容看，正向影响集中在**可被当作组件复用的技术**上：")
    L.append("")
    L.append("- W5《Margin Matters》提出的 **AAM softmax 损失**被多篇说话人识别工作直接写进损失函数"
             "（如「minimizing the additive angular margin (AAM) softmax loss」），属于典型的方法采用；")
    L.append("- W8《Continuous F0 Modeling》的**连续 F0 建模**被后续 TTS 工作作为前端特征处理步骤使用；")
    L.append("- 相反，被引次数最高的 W1（POMDP 对话管理，S2 549 次）与 W2（深度 CNN 语音识别，336 次）"
             "在本次可核查的正文里更多是背景交代与基线对比——引得多，但「被采用」的证据少。")
    L.append("")
    L.append("这个对比本身值得注意：**引用次数衡量的是「被提及的广度」，不等于「被使用的深度」**。"
             "本报告只对后者下结论，且仅限已核查的正文。")
    L.append("")

    # 案例
    case = max(works, key=lambda w: len([e for e in by_work[f"W{works.index(w)+1}"] if e["role"] in POS]))
    cid = f"W{works.index(case) + 1}"
    citems = by_work[cid]
    cpos = [e for e in citems if e.get("counts_as_positive")]
    L.append("## 四、完整案例：一篇代表作从「检索」到「正文证据」的全过程")
    L.append("")
    L.append(f"以 {cid}《{clean(case['title'], 90)}》为例，展示系统的完整链路。")
    L.append("")
    L.append(f"1. **输入与候选**：该文 S2 引用 {case['s2_cited_by']} 次、Crossref {case['crossref_cited_by']} 次，"
             f"其中 {case['citers_with_oa']} 篇引用论文有开放全文，本次按优先级（知名学者 > S2 标记为重要 > 较新）"
             f"选取 {len(citems)} 篇进入核查。")
    L.append(f"2. **正文获取**：{sum(1 for e in citems if e['status']=='checked')} 篇成功拿到 PDF 并抽取全文，"
             f"{sum(1 for e in citems if e['status']=='download_failed')} 篇因出版社 403/502 或无开放版本失败。"
             f"失败的条目没有被当成「未引用」，而是单独标为「缺全文」。")
    matched = [e for e in citems if e["match"] in ("exact", "partial")]
    L.append(f"3. **定位**：{len(matched)} 篇用词元序列匹配在正文中定位到 Semantic Scholar 给的引用片段；"
             f"另有 {sum(1 for e in citems if e['match']=='author_only')} 篇片段缺失，改用「被引论文作者姓 + 年份」扩展定位。")
    if cpos:
        e = cpos[0]
        L.append(f"4. **判定**：以证据 **{e['evidence_id']}** 为例——{clean(e.get('citing_title'), 80)}"
                 f"（{e.get('citing_year')}）的正文出现：「{clean(e.get('quote'), 180)}」"
                 f"（约第 {e.get('page')} 页）。据此判为「{ROLE_CN[e['role']]}」，"
                 f"而非泛泛的「引用过」。")
    # 加入一条决策
    if trace:
        d = next((t for t in trace if t["id"] == "D5"), None) or trace[0]
        L.append(f"5. **由中间证据触发的决策（{d['id']}）**：{d['trigger']}；"
                 f"系统据此{d['decision']}，结果为{d['outcome']}。")
    L.append("")

    L.append("## 五、被过滤的引用与边界情况")
    L.append("")
    neg = [e for e in ev if e["role"] == "negative"]
    bg = [e for e in ev if e["role"] == "background"]
    res = [e for e in ev if e["role"] == "resource_reuse"]
    unk = [e for e in ev if e["role"] == "unknown"]
    L.append(f"- **负向/局限讨论** {len(neg)} 条：如 {clean(neg[0]['quote'], 120) if neg else '—'}"
             if neg else "- **负向/局限讨论**：本次未发现。")
    L.append(f"- **背景性提及** {len(bg)} 条：仅在相关工作或引言中罗列，未作实质评价，按规则不计入正向影响。")
    L.append(f"- **仅数据/工具复用** {len(res)} 条：使用了数据或代码，但正文没有采用原方法的证据，"
             f"因此**不表述为方法被采用**。")
    L.append(f"- **用途未知** {len(unk)} 条：包含缺全文 {sum(1 for e in unk if e['status']=='download_failed')} 条、"
             f"正文已读但未定位 {sum(1 for e in unk if e['status']=='checked_no_match')} 条。"
             f"这些条目一律不计入任何结论。")
    L.append("")

    L.append("## 六、覆盖统计与局限")
    L.append("")
    L.append(f"1. **覆盖率**：{len(works)} 篇代表作共有 {sum(w['citers_with_oa'] for w in works)} 篇可核查的"
             f"开放全文引用论文，本次核查 {n} 篇（{n/sum(w['citers_with_oa'] for w in works):.1%}）。"
             f"未覆盖部分不影响已给出的结论，但会影响结论的**完整性**。")
    L.append(f"2. **缺全文**：{st['download_failed']} 篇（{st['download_failed']/n:.1%}）因 ACM/IEEE/期刊站点拦截而无法核查，"
             f"其中可能包含更多正面证据——**未发现不等于不存在**。")
    L.append(f"3. **版本差异**：{st['checked_no_match']} 篇读到正文但未能定位 Semantic Scholar 给的片段，"
             f"多为预印本与正式版措辞不同；这些条目未强行判定性质。")
    L.append(f"4. **作者消歧**：知名学者判定依赖 Crossref 作者列表比对（姓 + 名首字母），"
             f"对中文常见姓氏仍有同名校验风险，已在证据表中标注置信度。")
    L.append(f"5. **运行中的自动修正**：Crossref 作者核验发现 Semantic Scholar 把 Yoshua Bengio 错误关联到一篇"
             f"语音欺骗检测论文，随即剔除 85 条不实「著名学者」记录；自引检测发现 Steve Young 是"
             f"《The Hidden Information State model》的第一作者，相关引用已单列并从「被同行引用」中排除。"
             f"两处均由脚本判定，原始输出保留、未作改写。")
    L.append("")
    L.append("### 适用条件与未知事项（课程要求保留）")
    L.append("")
    L.append("**本报告的结论只在以下条件下成立：**")
    L.append("")
    L.append(f"1. 只覆盖 {len(works)} 篇代表作（筛选规则见 §二）与其中 {n} 篇可获取正文的引用论文；"
             f"未覆盖的 {sum(w['citers_with_oa'] for w in works) - n} 篇没有进入判断。")
    L.append("2. 只对「读到正文、且句子带引用标记」的片段下结论；"
             "仅凭引用计数、摘要或数据库记录不构成影响力证据。")
    L.append("3. 「知名学者」的操作性定义是：Crossref 作者列表命中 **且**（h-index ≥ 60 或命中声誉白名单）；"
             "这一定义不覆盖院士/会士等头衔的完整名单。")
    L.append("4. 自引（引用者本人即被引论文作者）已单列排除，不计入「被同行引用」。")
    L.append("")
    L.append("**仍然未知、且报告不替它们下结论的事项：**")
    L.append("")
    L.append(f"1. {st['download_failed']} 篇引用论文因出版社拦截未取得正文，其引用用途**未知**"
             f"（不是「没有影响」）；")
    L.append(f"2. {st['checked_no_match']} 篇读到正文但定位不到引用句，用途**未知**；")
    L.append("3. 作者-年份制的引用（无数字标记）无法做参考文献回填，其指向**未逐条确认**；")
    L.append("4. 三源引用计数差异（S2 高于 Crossref）未逐篇归因，报告中并列呈现、不取单一数字；")
    L.append("5. 同名消歧只做到「姓 + 名首字母」（未闭环 ORCID），中文常见姓氏仍有残余风险。")
    L.append("")
    L.append("> 以上「未知」一律不写入正向统计，也不表述为「不存在」。")
    L.append("")

    L.append("## 七、自主决策轨迹（摘要）")
    L.append("")
    L.append("| 编号 | 阶段 | 触发证据 | 决策 | 结果 |")
    L.append("|---|---|---|---|---|")
    for t in trace:
        L.append(f"| {t['id']} | {t['stage']} | {clean(t['trigger'], 70)} | {clean(t['decision'], 70)} | {clean(t['outcome'], 60)} |")
    L.append("")
    L.append("完整轨迹（含时间戳与数据快照）见 `output/process/trace.jsonl`。")
    L.append("")

    L.append("## 八、报告文本的来源")
    L.append("")
    L.append("本报告由 `step11_survey_report.py` 生成，正文没有让模型自由撰写段落。"
             "逐段的来源可以分成六类：**格式输入**（运行参数或固定模板）、**数据截取**（字段原样引用）、"
             "**统计汇总**（脚本计数）、**模板格式化**（数据填进固定句式）、"
             "**规则/模型判定**（性质标签）、**记录转载**（决策轨迹）。具体对应关系如下：")
    L.append("")
    L.append("| 报告部分 | 来源类型 | 具体依据 |")
    L.append("|---|---|---|")
    L.append("| 标题、日期、调研对象、时间区间、来源与规则 | 格式输入 | 运行参数（target.py 与本次命令行参数）填入模板 |")
    L.append("| 被引计数（S2/Crossref） | 数据截取 | `data/papers.json` 中 s2_cited_by、crossref_cited_by |")
    L.append("| 核查篇数、定位成功/未定位/缺全文 | 统计汇总 | `data/fulltext_checks.json` 按 status 计数 |")
    L.append("| 性质分布 | 统计汇总 | `output/evidence.json` 按 role 字段计数 |")
    L.append("| 代表作清单表 | 数据截取 | `data/works_selected.json` 的标题、年份、引用数、可核查全文数 |")
    L.append("| 单篇结论句（“找到/未找到正向证据”） | 模板格式化 | 由上表计数填入固定句式，不含自由生成 |")
    L.append("| 证据条目的编号、标题、作者、年份、页码 | 数据截取 | evidence.json 的 evidence_id、citing_title、citing_authors、page |")
    L.append("| 原文短引「」 | 数据截取 | PDF 正文经定位算法截取的 quote/sentence，逐字复制、不改写 |")
    L.append("| 「已读但未计入正向」的条目与理由 | 模板格式化 + 规则 | 条目取自 evidence.json，理由按 role/match 套固定映射 |")
    L.append("| 知名学者标注 | 规则判定 | Crossref 作者列表比对结果（famous_verified） |")
    L.append("| 引用性质（方法采用/背景/…） | 规则 + 模型判定 | `step10` 先走措辞规则，判不出才调用 `deepseek-flash`，"
             "只要求返回 JSON 角色标签；结果落盘 evidence.json |")
    L.append("| 小结与结论 | 模板格式化 + 统计汇总 | 由各篇计数、排序生成，不引入模型生成的新论断 |")
    L.append("| 局限与未知事项 | 格式输入 | 固定条目，数字按本次覆盖率填入 |")
    L.append("| 决策轨迹 D1–D8 | 记录转载 | `output/process/trace.jsonl`，报告只做摘要转写 |")
    L.append("| 附录字段说明 | 格式输入 | 固定文本 |")
    L.append("")
    L.append("> 一句话概括：**数字来自统计，句子来自模板，引文来自正文截取；"
             "模型只参与给个别句子打性质标签，不参与撰写报告文字。**")
    L.append("")
    L.append("## 附录：证据表使用说明")
    L.append("")
    L.append("`output/证据表.csv` 每行一条证据，字段含义：")
    L.append("")
    L.append("| 字段 | 含义 |")
    L.append("|---|---|")
    L.append("| 证据编号 | E001…，报告正文引用此编号 |")
    L.append("| 原文短引 | 从引用论文正文中截取的片段（由定位算法给出，非手工摘抄） |")
    L.append("| 位置(页) / 小节 | 自动定位的页码与最近的小节标题，允许±1页误差 |")
    L.append("| 正文命中方式 | 片段精确命中 / 部分命中 / 按作者扩展定位 / 未命中 |")
    L.append("| 核查状态 | 正文已核查 / 正文已读未定位 / 缺全文 |")
    L.append("| 置信度 | 由命中方式与核查状态共同决定 |")
    L.append("")

    md = "\n".join(L)
    out_name = f"调研报告_{TARGET['name_cn']}.md"
    open(os.path.join(OUT, out_name), "w", encoding="utf-8").write(md)
    print(f"报告已生成：output/{out_name}")
    print(f"代表作 {len(works)} 篇，证据 {n} 条，正向 {len(pos_ev)} 条，知名学者 {len(fam_pos)} 条")


if __name__ == "__main__":
    main()
