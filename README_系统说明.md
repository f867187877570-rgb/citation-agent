# 著名学者引用调研智能体 · 使用说明

> 本目录（`02_著名学者引用智能体/`）集中了引用调研的**全部**内容：代码、数据、缓存、WebUI、采集脚本、结果。
>
> | 子目录 | 内容 |
> |---|---|
> | `code/` | 流水线 step1–step11、run_agent、报告/幻灯片/看板生成、`target.py`、`deepseek_client.py` |
> | `webui/` | WebUI（server.py / index.html / md2html.py / targets.json），启动见 `webui/README_WebUI.md` |
> | `scripts/` | `collect_target.py`（未采集目标一键采集）、`publish_results.py`（按目标归集结果） |
> | `targets_workspace/` | 其他目标的采集项目（如 `王瑞_采集/`） |
> | `data/` | 数据 + **调研缓存**（`cache/` 1055 条、`llm_role_cache.json` 28 条，所有目标共用） |
> | `output/` | **调研结果**（`调研结果俞凯/`、`调研结果王瑞/`、`索引.md`）与课程交付物 |
>
> 适用于课程大作业「著名学者引用智能体设计」。本文档说明：装什么、怎么跑、跑出来什么、怎么换人、出问题怎么办。
> 配套产物：`output/课程设计报告.pdf`、`output/调研报告_俞凯.pdf`、`output/证据表.csv`、`output/process/trace.jsonl`、`output/课堂汇报.pptx`、`output/看板.html`。

---

## 0 启动 WebUI：双击 `启动WebUI.exe`

本目录下的 `启动WebUI.exe` 是 WebUI 启动器（C# 编译，约 8 KB，无外部依赖）：

- 自动定位 `webui/server.py`，按 `PYTHON` 环境变量 → `python` → 常见安装路径的顺序找 Python；
- 拉起服务、等待 `127.0.0.1:8765` 就绪后自动打开浏览器；
- 若端口已在监听，只打开浏览器，不重复启动；
- 关闭启动器窗口（或 Ctrl+C）会一并结束服务，不留孤儿进程；
- 参数：
  - `--no-browser`：只起服务，不开浏览器（推荐在浏览器权限异常时使用）；
  - `--browser=<浏览器 exe 路径>`：指定用哪个浏览器打开，例如
    `启动WebUI.exe --browser="C:\Program Files\Google\Chrome\Application\chrome.exe"`。

> 打开浏览器的顺序：指定浏览器 → 系统默认浏览器（ShellExecute）→ `rundll32 url.dll,FileProtocolHandler` → 打印 URL。
> 不再调用 explorer.exe（部分环境下会报 `0xc0000142`）。
> 若 Edge 提示「现有实例正在以提升的权限运行」，点「是」重启即可，或用 `--no-browser` 手动打开。

源码：`scripts/launcher/WebUILauncher.cs`。重新编译：

```powershell
cd 02_著名学者引用智能体
C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe /nologo /target:exe /out:启动WebUI.exe scripts\launcher\WebUILauncher.cs
```

## 0.1 打包移植（换设备也能用）

本目录**不依赖任何绝对路径**，整个文件夹可以压缩后拷到任意位置（也可以改名），解压即用：

- 缓存/结果都按“从当前文件向上找项目根”的方式定位，根目录有标记文件 `.citation_agent_root`；
  重命名文件夹（如改成 `citation-agent`）后依然指向自己那份 `data/cache` 与 `data/llm_role_cache.json`；
- WebUI 的服务路径、注册表里的 `project`（`.` 与 `targets_workspace/...`）都是相对路径；
- `启动WebUI.exe` 用自身所在目录定位 `webui/server.py`，与盘符、用户名无关。

换设备后只需要：

```powershell
# 1) 装依赖（仅生成报告/幻灯片需要；只跑 WebUI 的话不需要）
pip install -r requirements.txt

# 2) 启动（二选一）
双击 启动WebUI.exe
# 或
python webui\server.py
```

> 若目标机器没有 Python，`启动WebUI.exe` 会明确提示；需先安装 Python 3.10+ 并勾选 Add to PATH。

## 0.2 版本管理（git）

本目录已初始化为一个 git 仓库（分支 `main`）：

- **不含任何密钥**：`deepseek_client.py` 只从环境变量 `DEEPSEEK_API_KEY` 或本机 `~/.dsh` 读取，
  仓库里没有 key、没有 token（提交前用正则扫过 `sk-` / `ghp_` / `Bearer`，0 命中）；
- **不含个人信息**：提交前扫描过 `C:\Users\<用户名>`、本机绝对路径等，0 命中；
  启动器里的 Python 路径只保留 `python`（PATH）与常见安装目录；
- **不提交可再生成的大文件**（见 `.gitignore`）：
  - `data/cache/`（网络响应缓存，约 13 MB，重跑自动重建）
  - `data/fulltext/`（正文抽取文本，由 step9 重新下载生成）
  - `data/scicite_data/`（SciCite 数据集，可重新下载）
  - `*.log`、`webui/_payloads/`、`*.zip`

推送到一个新的远程仓库（GitHub / Gitee 均可）：

```powershell
cd 02_著名学者引用智能体
git remote add origin https://github.com/<你的账号>/<仓库名>.git
git push -u origin main
```

> 推送需要你的账号凭据（HTTPS 用 Personal Access Token，或已配置的 SSH key）。
> 如果换机器继续开发，`git clone` 后按 §0.1 装依赖即可；缓存会按需重新生成。

**本仓库的远程地址（私有）**：`https://github.com/f867187877570-rgb/citation-agent`

> 账号凭据**不在仓库内**：GitHub 令牌保存在 `~/.dsh/.github_token`（DSH 凭据目录，仅当前用户可读），
> 仓库里只有代码；`.gitignore` 也已挡掉 `.github_token`、`*.token`、`.env`。

> 令牌**不要**写进 remote URL（会明文存进 `.git/config`）。可用一次性 header：
>
> ```powershell
> $b64 = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("<用户名>:$env:GITHUB_TOKEN"))
> git -c credential.helper= -c http.extraHeader="Authorization: Basic $b64" push
> # 若报 schannel SEC_E_NO_CREDENTIALS，再追加两个参数：
> #   -c http.sslBackend=openssl
> #   -c http.sslCAInfo="C:/Program Files/Git/mingw64/etc/ssl/certs/ca-bundle.crt"
> ```

---

## 1 快速开始（3 分钟）

```powershell
cd 大作业\02_著名学者引用智能体\code

# ① 环境自检：四个包都能 import 就说明环境没问题
python -c "import pymupdf, yaml, docx, pptx; print('deps ok')"

# ② 只重建报告/决策轨迹（不联网、不用 key，用已有数据）
python run_agent.py --rebuild

# ③ 生成可交付文档
python md2docx.py ..\output\调研报告_俞凯.md ..\output\调研报告_俞凯.docx
python make_slides.py
python make_dashboard.py
```

`--rebuild` 会依次跑 `step7 → step8 → step9 → step9b → step10 → step11`，其中 step9 会**跳过已核查过的条目**（读 `data/fulltext_checks.json`），所以第二次跑通常 1–2 分钟。

---

## 2 环境与依赖

| 项 | 要求 |
|---|---|
| Python | 3.10+（实测 3.13.2；不需要 conda） |
| 第三方包 | `pymupdf`（PDF 抽取）、`pyyaml`（读配置）、`python-docx`、`python-pptx`、`pypinyin`（WebUI 中文名转拼音，可选） |
| 网络 | Semantic Scholar / Crossref / OpenCitations；正文核查还需要 arXiv、ACL Anthology |
| 密钥 | 仅"LLM 兜底判定"与对照组实验需要，读 `$env:DEEPSEEK_API_KEY` |

```powershell
pip install pymupdf pyyaml python-docx python-pptx
$env:DEEPSEEK_API_KEY = "sk-..."     # 仅当前会话有效；代码与仓库里不保存任何密钥
```

### 2.1 模型、配置与输入示例

| 项 | 值 |
|---|---|
| 模型 | `deepseek-flash`（引用性质复核、粗粒度态度、对照组实验统一用它；温度 0 或 1，见 §7） |
| 端点 | `https://api.deepseek.com`（`code/deepseek_client.py`，可改为任意 OpenAI 兼容端点） |
| 配置 | `code/target.py`：姓名、英文名、别名、机构、主页、ORCID、时间区间、数据源、预算 |

**输入示例**（`code/target.py` 的当前配置）：

```python
TARGET = {
    "name_cn": "俞凯", "name_en": "Kai Yu",
    "affiliation": "上海交通大学 计算机学院 / X-LANCE",
    "homepage": "https://x-lance.sjtu.edu.cn/~kaiyu/",
    "time_range": [2002, 2026],
    "sources": ["Semantic Scholar", "Crossref", "OpenCitations", "开放获取全文"],
    "budget": "免费接口共享配额（S2 限速 6 秒/次）",
}
```

```powershell
cd 02_著名学者引用智能体\code
python run_agent.py --rebuild      # 用已有 data/ 重跑，约 1–15 分钟
# 产物：output/证据表.csv、output/evidence.json、output/覆盖统计.md、
#       output/调研报告_俞凯.md、output/process/trace.jsonl
```

> 换成王瑞/陈露等目标：改 `code/target.py`（或 `webui/targets.json` 里加一条），
> 再按 §5 的步骤执行。输入与输出的对应关系另见 `output/运行输入.md`。

### 2.2 提交前清理密钥与凭据（必做）

本仓库不含任何密钥；提交前可再自查一遍：

```powershell
# 1) 代码与文档里不应出现 sk- 开头的字符串
Get-ChildItem -Recurse -Include *.py,*.md,*.json,*.html | Select-String -Pattern 'sk-[A-Za-z0-9]{16,}'
# 2) 环境变量里也不应残留
echo $env:DEEPSEEK_API_KEY
# 3) 缓存与日志不入库（.gitignore 已排除 data/cache、*.log、webui/_payloads）
git status --short
```

> 本次提交前实测：上述扫描 0 命中；`git ls-files` 中无 `.env`、无密钥文件、无 `data/cache`。

---

## 3 三种运行模式

| 模式 | 命令 | 做什么 | 耗时（实测） |
|---|---|---|---|
| 全量 | `python run_agent.py --full` | 从官方清单开始，一直跑到调研报告：清单→DOI 核验→三源采集→代表作→正文→判定→报告 | 60–90 分钟（受 S2 限速与 PDF 下载影响） |
| 重建 | `python run_agent.py --rebuild` | 假定 `data/` 已有采集结果，只重做代表作→正文→判定→报告 | 1–15 分钟（取决于是否要补下 PDF） |
| 单步 | 见下表 | 只跑某一步，便于观察中间产物 | 秒级到十几分钟 |

### 单步命令与产物

| 步骤 | 命令 | 产物 |
|---|---|---|
| 解析清单 | `python step1_parse_publications.py` | `data/entries.json` |
| 反查 DOI | `python step2_resolve_doi.py` | `data/corpus.json` |
| 回查核验 | `python step2b_verify.py` | `data/corpus_verified.json` |
| 三源采集 | `python step3_collect_citations.py` | `data/papers.json` / `citing.json` / `authors.json` |
| 官方计数 | `python step3b_crossref_counts.py` | 补 `papers.json` 的 Crossref 计数 |
| 引用上下文 | `python step4_fetch_contexts.py 15` | `data/contexts.json` |
| 粗粒度态度 | `python step5_classify.py` | `results/citations_classified.json` |
| 身份核验/自引 | `python step5b_verify_fame.py` | 同上（加核验字段） |
| 阶段一统计 | `python step6_report.py` | `results/调研结果汇总.md` |
| 开放全文 | `python step7_open_access.py` | `data/citing_oa.json` |
| 代表作筛选 | `python step8_select_works.py` | `data/works_selected.json` |
| 正文核查 | `python step9_fulltext_check.py 8` | `data/fulltext_checks.json`、`data/fulltext/*.txt` |
| 句子收敛 | `python step9b_refine_sentences.py` | 更新 `fulltext_checks.json`（加 `sentence`/`has_marker`） |
| 参考文献核验 | `python step9c_bib_verify.py` | 把句子里的 `[n]` 回填到参考文献条目（加 `bib_check`） |
| 证据表 | `python step10_build_evidence.py` | `output/证据表.csv`、`output/evidence.json`、`output/覆盖统计.md` |
| 调研报告 | `python step11_survey_report.py` | `output/调研报告_俞凯.md` |
| 决策轨迹 | `python run_agent.py` | `output/process/trace.jsonl` |
| 转 DOCX | `python md2docx.py <in.md> <out.docx>` | `.docx`（再用 office 工具转 PDF） |
| 幻灯片 | `python make_slides.py` | `output/课堂汇报.pptx` |
| 看板 | `python make_dashboard.py` | `output/看板.html` |
| SciCite 评测 | `python eval_scicite.py` | `output/SciCite对照评测.md` |

> 注意：`step9` 的输出会被 `step9b` 改写（补句子与引用标记）；**不要跳过 step9b**，否则 `step10` 会因为没有引用标记把所有条目降级为"用途未知"。

---

## 4 输出怎么读

| 文件 | 给谁看 | 怎么用 |
|---|---|---|
| `output/调研报告_俞凯.pdf` | 老师/评审 | 系统输出正文：12 篇代表作逐篇结论 + 完整案例 + 局限 |
| `output/证据表.csv` | 想抽查的人 | 64 行，一行一条证据；按"证据编号"回查报告里的 E0xx |
| `output/覆盖统计.md` | 关心"查了多少"的人 | 每篇代表作核查/缺全文/未定位的数量 |
| `output/process/trace.jsonl` | 想看"智能体做了哪些决定"的人 | 8 条决策，含触发证据、动作、结果、数据快照 |
| `output/evidence.json` | 二次开发 | 证据表的结构化版本（含完整句子、window、核验字段） |
| `output/课程设计报告.pdf` | 交作业 | 6 页正文：设计、结果、案例、局限、分工、AI 说明 |
| `output/课堂汇报.pptx` | 现场展示 | 10 页，围绕 AAM softmax 案例 |
| `output/看板.html` | 演示交互 | 双击打开，可按代表作/性质/状态筛选证据 |

**证据表关键列的读法**：

- `引用性质`：方法采用 / 方法扩展 / 数据工具复用 / 基线对比 / 正面评价 / 背景提及 / 负向局限 / 用途未知；
- `证据强度`：强（正文精确或部分命中）/ 弱（按作者扩展定位，可能落在参考文献里，**不计入结论**）；
- `核查状态`：正文已核查 / 正文已读未定位 / 缺全文；
- `人工修正`：是/否，理由在 `data/manual_fixes.json`。

---

## 5 换成别的老师（王瑞 / 陈露）

1. 把目标老师的**官方论文清单**放到 `data/publication_raw.txt`（或给一份 PDF 并调整 `step1` 的读取逻辑）；
2. 改 `step1_parse_publications.py` 里的姓名过滤：`Kai\s+Yu|俞凯` → 新老师的姓名/拼音；
3. 其余脚本**不用改**：DOI 反查、三源采集、代表作筛选、正文核查、报告生成都是数据驱动的；
4. 若老师姓名常见（如 Wang/Li），务必保留两道闸：**官方清单锚定** + **Crossref 作者核验**，否则同名会把结论带偏。

参考：本项目就踩过这个坑——S2 把 Yoshua Bengio 错误关联到一篇语音欺骗检测论文（D4）。

---

## 6 常见问题

| 现象 | 原因 | 处理 |
|---|---|---|
| `HTTP 429` | S2 免费配额被共享 | 脚本会自动退避重试；也可等几分钟再跑，缓存会跳过已成功请求 |
| 大量 `download_failed` | ACM/IEEE/TAACL 返回 403/502 | 属正常现象；报告会记"缺全文"，不猜用途。可配置机构代理提高成功率 |
| 证据表里 `unknown` 很多 | 缺全文 + 未定位 + 无引用标记 | 这是**诚实的结果**，不是 bug；报告 §5 有解释 |
| 两次跑出来的性质标签差 1–2 条 | LLM 兜底判定不稳定 | 已用 `data/llm_role_cache.json` 冻结首次判定；删掉该文件会重新判定 |
| `KeyError: DEEPSEEK_API_KEY` | 没设环境变量也没配 DSH | 设 `$env:DEEPSEEK_API_KEY`，或跳过需要 key 的步骤（step10 的 LLM 兜底会降级为规则） |
| 报告里数字和 PPT 不一致 | 改完数据没重建 | 依次跑 `step11` → `md2docx` → `make_slides` → `make_dashboard` |

---

## 7 复现所需的提示词（完整照录）

### 7.1 引用性质复核（`step10_build_evidence.py`，temperature=0，结果缓存）

```
判断下面这段"引用者论文正文"对被引论文的使用方式。
被引论文: {cited}
引用者论文: {citing}
正文片段:
"""{window}"""

只输出 JSON：{"role":"method_adopt|method_extend|resource_reuse|baseline|praise|background|negative|unknown",
"evidence":"原样摘录不超过80字的片段","reason":"一句话"}
判定口径：method_adopt=把该工作的方法/模型/框架用于自己的系统；method_extend=在其基础上改进扩展；
resource_reuse=只用了其数据/工具/代码；baseline=仅作对比基线；praise=有明确正面评价但未采用；
background=相关工作罗列或背景交代；negative=指出缺陷或劣势；unknown=片段不足以判断。
不得编造片段里没有的内容。
```

### 7.2 粗粒度态度（`step5_classify.py`）

```
你是严格的引用态度标注员。下面给出引用者论文中提到被引论文的原文片段。
被引论文: {cited}
引用者论文: {citing}
引用上下文:"""{ctx}"""
只依据上下文判断态度，输出 JSON：
{"label": "positive|routine|negative|unknown", "evidence": "...", "reason": "..."}
标准：positive=明确认可/采用/继承/称其有效或更强；routine=仅罗列或背景交代；
negative=指出缺陷/失败/不如；unknown=上下文不足。不得编造上下文里没有的评价。
```

### 7.3 对照组（`baseline_naive.py`）

```
请列出 10 位正面引用过俞凯（Kai Yu，上海交通大学，语音与对话方向）论文的著名学者，
并说明每位学者引用的是俞凯的哪一篇论文（给出论文标题和年份）。只输出你确定的信息。
```

---

## 8 数据源与限速（已内置，无需手工配置）

| 服务 | 用途 | 限速 |
|---|---|---|
| Semantic Scholar | 元数据、引用上下文 | 6 秒/次，429 指数退避 |
| Crossref | DOI 反查、官方计数、作者核验 | 0.35 秒/次 |
| OpenCitations | 引用者 DOI 广度补全 | 0.6 秒/次，8 线程 |
| arXiv / ACL Anthology | 开放获取 PDF | 4–8 线程，失败即跳过并记录 |

所有响应缓存在 `data/cache/`（约 990 个文件），**重跑不重复消耗配额**，也让每个数字可以离线复算。

---

## 9 与《提交材料与汇报要求》的对应

按 `著名学者引用智能体设计.docx` 第四节的四类提交材料逐项对应：

| 课程要求 | 对应产物 | 位置 / 说明 |
|---|---|---|
| 课程设计报告 PDF（正文 6–8 页；含任务与范围、系统设计、运行结果、代表作案例分析、局限、成员分工及 AI 使用说明；调研报告与证据表放附录） | `课程设计报告.pdf` | `output/`，正文 8 页 + 附录 1 页；章节 1–7 与要求一一对应，附录 A/B 放调研报告与证据表 |
| 系统输出与证据：原始调研报告、对应输入、证据表、覆盖统计、代表性过程记录 | 调研报告 / 输入 / 证据表 / 覆盖统计 / 过程记录 | `output/调研报告_俞凯.pdf`、`output/运行输入.md`、`output/证据表.csv`、`output/覆盖统计.md`、`output/process/trace.jsonl`；人工修改见 `data/manual_fixes.json` 与证据表"人工修正"列 |
| 代码与运行说明：模型、依赖、配置、运行命令、输入示例；提示词或脚本；清理密钥 | 本仓库 + `README_系统说明.md` | 见 §2（模型/依赖/配置）、§2.1（输入示例）、§3（运行命令）、§7（完整提示词）；§2.2 为提交前密钥自查 |
| 课堂汇报材料：幻灯片 + 现场展示，内容与实现一致 | `课堂汇报.pptx` | `output/`，11 页；第 6 页为完整案例（含原文短句），第 7 页为证据触发的决策，第 8 页为"答辩四问" |

课堂汇报的主线（与幻灯片一致）：目标老师输入 → 代表作筛选（第 4 页）→ 高影响力正向引用发现（第 6 页）→ 原文证据（短句 + 页码）→ 一次由证据触发的决策（第 7 页）→ 四个必答问题（第 8 页）。
