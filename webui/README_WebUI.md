# WebUI 使用说明（扩展项：交互界面与可视化展示）

课程文档列的扩展方向之一是"在命令行运行基础上设计交互界面或可视化看板"。本目录实现了这个扩展：
**输入调研目标 → 冲突时点选候选 → 实时进度 → 结果报告/证据表/覆盖统计**。

## 1 启动

```powershell
cd 大作业\02_著名学者引用智能体\webui
python server.py
# 打开 http://127.0.0.1:8765
```

- 只依赖 Python 标准库（`http.server` + `subprocess`），**不需要 FastAPI/Flask**；
- 换端口：`$env:WEBUI_PORT=9000; python server.py`；
- 服务器只是"观察窗"，真正执行的是各项目的 `run_agent.py`。

## 2 使用流程

1. **输入目标**：例如 `俞凯`、`Kai Yu`、`王瑞`、`Rui Wang`；
2. **消歧（本地 + 联网两级）**：
   - 先查本地注册表：唯一命中 → 直接给出确认卡片；命中多个 → 返回候选卡片；
   - **本地没有 → 立即联网按姓名检索**（Semantic Scholar 作者检索 + OpenAlex 补机构），
     并用归一化姓名判断"有没有同名学者"：
     - 只有 1 位同名/唯一档案 → 直接返回**唯一选项**；
     - 有 2 位及以上同名 → 返回**全部候选**，每位附「单位 / 主页 / 论文数 / 引用数 / h-index / 被引最高的 3 篇代表作」；
     - 没有完全同名、只有模糊匹配 → 返回最接近的 3 条，并明确标注"未找到完全同名档案"；
3. **未采集的目标可以直接采集**（见 §2.1）；
4. **运行**：点"选择并开始"，可选
   - 增量重建（`run_agent.py --rebuild`，复用缓存与已核查条目，约 1–3 分钟）
   - 从头全量（`--full`，重新拉三源数据，10 分钟以上）
5. **进度**：顶部 16 个阶段标签实时高亮，下方滚动日志逐行输出（SSE 推送）；
6. **结果**：运行结束自动加载
   - 调研报告（Markdown → HTML 渲染，含表格）
   - 证据表（可按"引用性质/核查状态/关键词"筛选）
   - 覆盖统计
   - 下载链接：报告 PDF / 证据表 CSV / Markdown
   - 结束后自动归集到 `02_著名学者引用智能体/output/调研结果<姓名>/`

### 2.1 未采集目标：一键启动采集

对 `status=not_built`（或工作目录缺失）的目标，卡片上会出现 **「启动采集」** 按钮：

```
点击 → 二次确认（说明数据源、步骤、预计耗时）
     → 后台执行 collect_target.py：
          ① 建项目目录（复制代码骨架，不带数据）
          ② 按候选信息生成 code/target.py（姓名/别名/姓/名/ORCID/时间区间）
          ③ 拉种子：ACL Anthology 作者页（若配置）+ Semantic Scholar 档案，按 DOI 去重
          ④ 依次跑 step1..step6（解析→DOI 反查→回查核验→三源采集→上下文→阶段统计）
          ⑤ 回写 targets.json：status=ready
     → 完成后自动刷新目标列表，按钮变为「选择并开始」
```

日志实时显示在"运行进度"面板（与调研共用同一个 SSE 通道）。

**消歧线索的要求**：采集需要至少一个可定位的线索——`acl_person`（ACL Anthology 作者页，
如 `rui-wang-2503`）或 `s2_author_id`。两者都没有的候选，按钮会置灰并提示"缺少消歧线索"。

**同名风险**：若只给了 S2 档案且该姓名很常见，S2 的作者档案可能混入他人论文。
可以在 `targets.json` 里给该目标加 `coauthor_hint`（如 `["Kai Yu"]`），采集时只保留
与这些合作者共现的论文；过滤后为空会自动回退并提示。

## 3 冲突处理的设计

| 情况 | 行为 |
|---|---|
| 输入与某个已建库目标唯一匹配 | `resolved`，显示确认卡片 |
| 输入命中多个本地目标（同名） | `choose`，返回候选卡片，标明"已建库/未建库"与原因 |
| 本地无匹配 → 联网检索到 1 位同名 | `resolved`，提示"找到 1 位同名学者，可直接启动采集" |
| 本地无匹配 → 联网检索到多位同名 | `choose`，返回全部候选：单位/主页/论文数/引用数/h-index/代表作（最多 3 篇） |
| 联网只找到模糊匹配 | `choose`，返回最接近的 3 条，并提示"未找到完全同名档案" |
| 联网失败或被限流（429） | `choose`，提示稍后重试或改用英文名，同时保留本地目标可选 |

**数据来源与缓存**：
- 作者检索：`Semantic Scholar /author/search`（字段含 `papers.title/year/venue/citationCount/externalIds`，一次请求带回代表作与 DOI）；
- 中文名优先走拼音：
  - S2 直接检索中文名若没有同名英文档案，系统用 **pypinyin** 转写后再检一次（`李飞飞 → Feifei Li / Fei-Fei Li`、`张亚勤 → Yaqin Zhang / Ya-Qin Zhang`）；
  - OpenAlex 也用拼音查机构（复姓按 `欧阳 → Ouyang`，双字名会给 `Fei Fei Li`、`Fei-Fei Li` 两种写法）；
- 机构补全（按可信度分三级）：
  1. **DOI 核验（高）**：用代表作 DOI 查 OpenAlex 作品，从 `authorships` 里按姓名匹配拿 `institutions` → 显示「XX（据代表作 DOI 核验）」；
  2. **姓名/拼音匹配（中）**：OpenAlex `/authors?search=` 按姓名打分匹配 → 显示「XX（OpenAlex 同名档案）」或「XX（按拼音 Qi Lu 匹配）」；
  3. **同名多机构（低）**：同一姓名匹配到多家机构 → 显示「同名多机构：A / B / C（需人工核实）」，不硬选；
  4. 拼音也查不到时，中文名只给「未登记（OpenAlex 同名候选：XX）」提示；
- 缓存：`webui/_author_cache.json`（只缓存查到的结果，30 天过期；已加入 `.gitignore`）；
- 限速：S2 免费接口约 6 秒/次，首次检索 10–40 秒属正常，之后走磁盘缓存秒回。

候选来自 `webui/targets.json`（本地注册表，`project` 字段是相对 `02_著名学者引用智能体` 的路径，`.` 表示主项目自身）。新增可运行目标时，在该文件加一条：
`id / name_cn / name_en / aliases / affiliation / homepage / project / status / note`，
`project` 指向项目目录、`status` 设为 `ready` 即可。联网检索到的候选可直接点「启动采集」，无需手工登记。

## 4 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 单页界面 |
| GET | `/api/targets` | 已注册目标 |
| POST | `/api/resolve` | `{query}` → `{kind:"resolved"|"choose", target/candidates}` |
| POST | `/api/run` | `{target_id, mode}` → `{run_id}` |
| GET | `/api/stream?run=` | SSE：`stage` / `log` / `done` 事件 |
| GET | `/api/report?run=` | 渲染后的报告 HTML + 证据表 JSON + 文件清单 |
| GET | `/files?target=&name=` | 下载 PDF/CSV/MD |

## 5 与"看板.html"的关系

- `02_著名学者引用智能体/output/看板.html`：**静态**看板，打包了固定一次运行的结果，双击即开、无需服务器；
- 本目录的 WebUI：**动态**入口，可以换目标、真跑流水线、实时看日志。

两者互补：课堂演示用 WebUI（能演示"输入→消歧→运行→出报告"），离线交付用静态看板（评委不装环境也能看）。

## 6 已知限制

1. 只允许对 `status=ready` 的目标运行；未建库目标需要先在命令行跑 `step0/step1` 采集种子；
2. 同一时间只建议跑一个任务（服务器不开多任务调度，避免触发 S2 限流）；
3. 运行日志是子进程 stdout，**不做持久化**（真正的过程记录在项目 `output/process/trace.jsonl`）；
4. 前端未做移动端适配，建议桌面浏览器。
