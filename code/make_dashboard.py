"""make_dashboard.py —— 生成单文件可视化看板（加分项：交互界面）。

不引入任何前端框架与网络依赖：数据和脚本都内嵌在一个 HTML 里，双击即可打开。
看板提供：总览卡片、按代表作/性质/核查状态筛选的证据表、决策时间线。
"""
from __future__ import annotations

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "output")
DATA = os.path.join(HERE, "..", "data")

ROLE_CN = {"method_adopt": "方法采用", "method_extend": "方法扩展", "resource_reuse": "数据/工具复用",
           "baseline": "基线对比", "praise": "正面评价", "background": "背景提及",
           "negative": "负向/局限", "unknown": "用途未知"}
STATUS_CN = {"checked": "正文已核查", "checked_no_match": "正文已读未定位",
             "download_failed": "缺全文", "parse_failed": "解析失败"}

HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>俞凯代表作引用影响力看板</title>
<style>
:root{--navy:#1f3355;--accent:#c0392b;--bg:#f5f7fa;--line:#dfe5ee;}
*{box-sizing:border-box}
body{margin:0;font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;background:var(--bg);color:#333}
header{background:var(--navy);color:#fff;padding:22px 32px}
header h1{margin:0;font-size:24px;font-weight:600}
header p{margin:6px 0 0;color:#c3cede;font-size:13px}
.wrap{padding:22px 32px 60px}
.cards{display:flex;gap:14px;flex-wrap:wrap;margin-bottom:20px}
.card{background:#fff;border:1px solid var(--line);border-radius:10px;padding:14px 18px;min-width:150px;flex:1}
.card .n{font-size:28px;font-weight:700;color:var(--navy)}
.card .l{font-size:12px;color:#77839a;margin-top:2px}
.panel{background:#fff;border:1px solid var(--line);border-radius:10px;padding:16px 18px;margin-bottom:18px}
.panel h2{margin:0 0 12px;font-size:16px;color:var(--navy)}
select,input{font-size:13px;padding:6px 8px;border:1px solid var(--line);border-radius:6px;background:#fff}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid #eef1f6;vertical-align:top}
th{position:sticky;top:0;background:#f0f3f8;color:var(--navy);font-weight:600}
tr:hover td{background:#fafbfd}
.tag{display:inline-block;padding:1px 7px;border-radius:10px;font-size:11px;white-space:nowrap}
.t-pos{background:#e8f5ec;color:#1e7a3c}
.t-bg{background:#eef1f6;color:#5a6678}
.t-neg{background:#fdecea;color:#a5281b}
.t-unk{background:#fff4e0;color:#8a6116}
.q{color:#555;font-family:Consolas,monospace;font-size:11.5px}
.tl{border-left:2px solid var(--line);margin-left:8px;padding-left:16px}
.tl .it{margin-bottom:14px;position:relative}
.tl .it:before{content:'';position:absolute;left:-22px;top:4px;width:9px;height:9px;border-radius:50%;background:var(--accent)}
.tl .id{font-weight:700;color:var(--navy);font-size:12.5px}
.tl .d{font-size:12.5px;color:#444;margin-top:3px}
.tl .m{font-size:11.5px;color:#8892a4;margin-top:3px}
</style></head><body>
<header>
  <h1>俞凯教授代表作 · 引用影响力核查看板</h1>
  <p>数据来源：Semantic Scholar / Crossref / OpenCitations / 开放获取全文　｜　
     统计口径：仅统计实际读到正文并定位到引用语境的条目</p>
</header>
<div class="wrap">
  <div class="cards" id="cards"></div>

  <div class="panel">
    <h2>决策轨迹（由中间证据触发）</h2>
    <div class="tl" id="trace"></div>
  </div>

  <div class="panel">
    <h2>证据表</h2>
    <div style="margin-bottom:10px;display:flex;gap:10px;flex-wrap:wrap">
      <select id="fWork"><option value="">全部代表作</option></select>
      <select id="fRole"><option value="">全部性质</option></select>
      <select id="fStatus"><option value="">全部核查状态</option></select>
      <input id="fKw" placeholder="搜索引用论文 / 作者 / 原文" style="flex:1;min-width:220px">
    </div>
    <div style="max-height:620px;overflow:auto">
      <table>
        <thead><tr><th>编号</th><th>代表作</th><th>引用论文</th><th>性质</th><th>状态</th>
        <th>原文短引（自动定位）</th><th>页</th><th>知名学者</th></tr></thead>
        <tbody id="rows"></tbody>
      </table>
    </div>
    <p style="font-size:12px;color:#8892a4;margin:10px 0 0" id="count"></p>
  </div>
</div>
<script>
const DATA = __DATA__;
const TRACE = __TRACE__;
const ROLE = __ROLE__;
const STATUS = __STATUS__;
const POS = new Set(["method_adopt","method_extend","praise"]);

function card(n,l){return `<div class="card"><div class="n">${n}</div><div class="l">${l}</div></div>`}
const d=DATA;
const nPos=d.filter(x=>x.counts_as_positive).length;
const nFam=d.filter(x=>x.counts_as_positive&&x.famous_verified).length;
const nChecked=d.filter(x=>x.status==="checked").length;
const nMiss=d.filter(x=>x.status==="download_failed").length;
document.getElementById("cards").innerHTML=
  card(d.length,"正文核查引用论文")+card(nChecked,"正文定位成功")+card(nMiss,"缺全文（未纳入判断）")+
  card(nPos,"实质性正向证据")+card(nFam,"其中知名学者")+card(8,"代表作");

document.getElementById("trace").innerHTML=TRACE.map(t=>`
  <div class="it"><div class="id">${t.id} · ${t.stage}</div>
  <div class="d">${t.decision}</div>
  <div class="m">触发：${t.trigger}｜结果：${t.outcome}</div></div>`).join("");

const wSel=document.getElementById("fWork"), rSel=document.getElementById("fRole"), sSel=document.getElementById("fStatus");
[...new Set(d.map(x=>x.work))].sort().forEach(w=>wSel.add(new Option(w,w)));
[...new Set(d.map(x=>x.role))].forEach(r=>rSel.add(new Option(ROLE[r]||r,r)));
[...new Set(d.map(x=>x.status))].forEach(s=>sSel.add(new Option(STATUS[s]||s,s)));

function tag(role){
  const c=POS.has(role)?"t-pos":(role==="negative"?"t-neg":(role==="unknown"?"t-unk":"t-bg"));
  return `<span class="tag ${c}">${ROLE[role]||role}</span>`;
}
function render(){
  const w=wSel.value,r=rSel.value,s=sSel.value,kw=document.getElementById("fKw").value.toLowerCase();
  const rows=d.filter(x=>(!w||x.work===w)&&(!r||x.role===r)&&(!s||x.status===s)&&
     (!kw||JSON.stringify(x).toLowerCase().includes(kw)));
  document.getElementById("rows").innerHTML=rows.map(x=>`<tr>
    <td>${x.evidence_id}</td><td>${x.work}</td>
    <td>${(x.citing_title||"").slice(0,60)}<br><span style="color:#8892a4">${x.citing_year||""}</span></td>
    <td>${tag(x.role)}${x.manual_fix?' <span class="tag t-unk">人工修正</span>':''}</td>
    <td>${STATUS[x.status]||x.status}</td>
    <td class="q">${(x.sentence||x.quote||"").slice(0,150)}</td>
    <td>${x.page||"-"}</td>
    <td>${x.famous_name||""}</td></tr>`).join("");
  document.getElementById("count").textContent=`显示 ${rows.length} / ${d.length} 条`;
}
[wSel,rSel,sSel].forEach(e=>e.onchange=render);
document.getElementById("fKw").oninput=render;
render();
</script></body></html>
"""


def main():
    ev = json.load(open(os.path.join(OUT, "evidence.json"), encoding="utf-8"))
    trace = [json.loads(l) for l in open(os.path.join(OUT, "process", "trace.jsonl"), encoding="utf-8")]
    slim = [{k: e.get(k) for k in ("evidence_id", "work", "citing_title", "citing_year", "role",
                                   "status", "sentence", "quote", "page", "famous_name",
                                   "famous_verified", "counts_as_positive", "manual_fix")} for e in ev]
    html = (HTML.replace("__DATA__", json.dumps(slim, ensure_ascii=False))
                .replace("__TRACE__", json.dumps(trace, ensure_ascii=False))
                .replace("__ROLE__", json.dumps(ROLE_CN, ensure_ascii=False))
                .replace("__STATUS__", json.dumps(STATUS_CN, ensure_ascii=False)))
    path = os.path.join(OUT, "看板.html")
    open(path, "w", encoding="utf-8").write(html)
    print("saved", path, len(html), "bytes")


if __name__ == "__main__":
    main()
