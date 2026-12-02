# ReadWise · 英文文章划词阅读与词汇训练系统

> 粘贴一篇文章 → 选中单词看「词性 + 中文释义 + 词缀拆解」→ 查过的词自动进生词本 → 从生词本出双向练习题。

零第三方依赖（Python 标准库即可运行）· 数据全部落在本地 SQLite · 断网可用 · 可选接入大模型

![阅读与划词](docs/reader.png)

## 为什么做这个

读英文文章最烦的不是生词，是**打断**：选中 → 复制 → 切到词典 → 粘贴 → 看释义 → 切回来 → 重新找到刚才那段。

ReadWise 把这一串压成一步：文章里选中就在右侧出卡片，正文不遮挡、选中位置留高亮。更关键的是——查过的词会被记下来（词 + 原句 + 出处），收藏之后可以直接拿它出题。「查」这个动作的副产品，变成了下一轮复习的题库。

- 单词卡：词性（结合上下文判断）、中文释义、音标、原形、**词缀拆解（每个词根都带释义）**、原句语境
- 句子卡：**只给整句译文**，不做逐词对照，避免退化成机翻阅读
- 缩写/所有格自动还原：`don't` → do not、`government's` → government
- 划词漏选一截也能查：选区自动补全到完整单词
- 出题：中译英 / 英译中 / 混合，干扰项从「同词性 → 同词缀 → 同文章」的词里抽

## 快速开始

```bash
python run.py                 # 默认 http://127.0.0.1:8137
python run.py --port 9000     # 换端口
```

Windows 上也可以直接双击 **`启动ReadWise.bat`**（会自动开浏览器）。

打开页面后点左下角「载入示例文章」即可体验。Python 3.9+，不需要 `pip install` 任何东西。

> 想换成完整词库：把 [ECDICT](https://github.com/skywind3000/ECDICT) 的 `ecdict.csv` 放进 `data/`，在设置页点「重新加载词库」（约 3 秒），词库从 1.7k 涨到 36 万。

## 功能

| 模块 | 已实现 |
|---|---|
| 文章 | 粘贴导入、自动分段断句、段落—句子索引、文章列表、删除（级联删记录） |
| 阅读 | 逐段渲染、选中即查、选中态高亮、句子/短语/单词三种粒度自动分流；选区落在单词中间会**自动补全成完整单词**（漏选一截也能查） |
| 单词卡 | 词性（含上下文判定）、中文释义、音标（有则显示）、原形与词形说明、**缩写/所有格还原**（don't、government's）、**词缀拆解（每个词根都带中文释义）**、原句语境、一键收藏、**AI 语境释义**；词库外单词自动由大模型补释义（可关） |
| 句子卡 | **只给整句译文**（大模型翻译；未配置或超时自动降级为离线直译并在界面标注），原文默认折叠 |
| 查询记录 | 自动写入（词 + 原句 + 文章 + 次数），按文章/关键词筛选，单条删除、按文章清空 |
| 生词本 | 收藏/取消、搜索、状态筛选（未练/练习中/已掌握）、CSV 导出 |
| 出题 | 从中译英 / 英译中 / 混合、选择或拼写、题量 5–20；干扰项按「同词性 → 同词缀 → 同文章」优先抽取；逐题即时判分 + 词条复盘；结果回写掌握状态 |
| 设置 | 大模型接口配置与连通性测试、词库热加载、统计、缓存清理 |

![AI 语境释义](docs/ai.png)
![生词本](docs/favorites.png)
![出题](docs/quiz.png)

## 目录结构

```
readwise/
├── run.py                  启动入口
├── 启动ReadWise.bat        Windows 一键启动（开服务 + 开浏览器）
├── app/
│   ├── server.py           HTTP 路由（REST/JSON + 静态文件）
│   ├── db.py               SQLite：文章/记录/收藏/试卷/缓存/设置
│   ├── nlp.py              断句、分词、词形还原、词性判定、词缀拆解
│   ├── dict.py             词库合并、词条组装、近形词
│   ├── affixes.py          前缀/后缀/词根/不规则变化表
│   ├── quiz.py             出题、干扰项、判分、掌握度回写
│   └── translate.py        句子翻译（大模型 / 离线直译降级）
├── data/
│   ├── dict_core.py        内置词库 1748 词（word|pos|中文|音标）
│   ├── ecdict.csv          （可选，自行下载）完整词库
│   └── readwise.db         （运行时生成）SQLite 数据，已在 .gitignore 中排除
├── static/                 index.html / app.css / app.js（无框架）
├── tests/                  test_core.py（单元测试）、smoke_api.py（接口冒烟）
│                           check_frontend.js（前端纯函数）、llm_live_check.py（大模型联调）
└── docs/                   界面截图
```

## 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` `/api/stats` `/api/demo` | 健康检查、统计、示例文章 |
| GET/POST/DELETE | `/api/articles[/id]` | 文章增删查（含 segments 索引） |
| POST | `/api/lookup` | `{word, sentence, article_id}` → 词条卡（命中缓存仍会累加查询次数） |
| POST | `/api/translate` | `{sentence}` → `{text, provider, note}` |
| GET/DELETE | `/api/records[/id]`，`/api/records/clear` | 记录读写 |
| GET/POST/DELETE | `/api/favorites[/word]`，`/api/favorites/status` | 生词本 |
| POST | `/api/quiz/build` `/api/quiz/answer` `/api/quiz/submit` | 出题、即时判分、交卷回写 |
| GET/POST | `/api/settings`，`/api/settings/test-llm` | 配置与连通性测试 |
| POST | `/api/explain` | `{word, sentence}` → AI 语境释义（词性 / 句中释义 / 例句），未配置时返回 `{ok:false}` |
| GET | `/api/export/favorites` | 导出 CSV（带 BOM，Excel 直接打开） |

## 几个实现要点

**1. 选区到句子的映射不做字符级对齐。** 导入时给每句生成 `p{段}s{句}` 编号并写进 DOM 的 `data-sid`，划词时向上找最近的 `.sent` 容器即可确定上下文句子，避开各浏览器 offset 计算差异。

**2. 词性不靠单字查表。** 词库给的是「n./v.」这种候选集，`resolve_pos` 再叠上下文规则（`the/a` 后倾向名词、`very` 后倾向形容词、情态动词后倾向动词）与后缀线索；变形词（`-s/-ed/-ing`）单独给出「动词的 -ed 形式」这类标注，而不是笼统套原形词性。

**3. 词缀拆解可验证。** `decompose()` 枚举 0–2 层后缀组合 × 全部前缀，每一步都用 `前缀 + 词干 + 后缀 == 原词` 复核，拼不回来直接丢弃；再按「词根是否常用词 + 词根占比 + 词缀层数」打分选最优。这条打分规则踩过两个坑：`improve` 会被拆成 `im- + prove`，`moderately` 会被 ECDICT 里的生僻词 `moder` 抢走词根——所以词根要按 ECDICT 的词频/考试标签加权，并否决「连着两个屈折后缀」这种不存在的组合（`happiness` 不是 `happin + -es + -s`）。

**4. 降级是设计而不是补丁。** 常见词只查本地库；词缀优先走规则；译文优先大模型，没配 API 或超时都退回离线直译，并在界面上明确标「离线直译」。查询结果按「词 + 语境」哈希进 SQLite 缓存。

## 接入大模型（已在 DeepSeek 上实测）

设置页填入，或直接写进配置表：

| 项 | 值 |
|---|---|
| 服务地址 | `https://api.deepseek.com` |
| 模型 | `deepseek-flash`（快，~1.5 s；`deepseek-v4-pro` 更准但约 4–5 s） |
| API Key | 自己的 `sk-…`（只存本机 `data/readwise.db` 的 settings 表，接口不会回传） |
| 超时 | 15–20 s |

大模型承担两件事：

1. **整句翻译**——选中句子后侧栏只给译文，不再出现「离线直译」标记；
2. **AI 语境释义**——词条卡上的「✨ AI 语境释义」按钮，返回该词在**当前这句话里**的中文释义、词性、解释与一个新例句；
3. **未收录词补全**——词库没有的词（人名、地名、专业术语）自动补一条词典释义 + 例句，卡片标「AI 补全」（设置里可关）。

![未收录词由 AI 补全](docs/fallback.png)

实测（`deepseek-flash`，本机 2026-12-01）：`test-llm` 1.7 s、句子翻译 1.4–1.6 s、语境释义 1.5 s，三者都按内容哈希进 SQLite 缓存，二次命中约 2 ms。断开或超时会自动降级，不会卡住阅读。

> 提交作业前记得把密钥清掉：设置页把 Key 置空后保存，或直接删 `data/readwise.db`（会同时清空文章与生词本）。

## 可选增强（不改代码，放文件/填配置即可）

- **完整词库（ECDICT）**：把 `ecdict.csv`（含 word/phonetic/translation 列，约 66 MB）放进 `data/`，到设置页点**「重新加载词库」**即可热加载（约 3 秒，不用重启），词库从 1.7k 涨到 36 万。换词库后旧的词条缓存会自动作废，不会再有"明明装了词库还显示未收录"的情况。
  也可以直接 `python run.py` 启动时自动加载（启动会慢约 3 秒）。
- **spaCy**：`pip install spacy && python -m spacy download en_core_web_sm` 后重启，词性标注与词形还原自动切到 spaCy（`/api/health` 里的 `spacy` 会变成 true）。

## 测试

```bash
python -m unittest discover -s tests -v      # 18 个单元测试：断句/还原/拆解/出题/判分/数据库
python tests/smoke_api.py                     # 需要先启动服务：26 项接口链路（可设 READWISE_URL 指向别的实例）
node --check static/app.js                    # 前端语法
node tests/check_frontend.js                  # 前端纯函数：划词补全、单词判定（12 项）
node tests/check_static.js                    # DOM 引用完整性检查

# 真实大模型联调（会消耗 token）
set DEEPSEEK_KEY=sk-...
python tests/llm_live_check.py                # 13 项：配置/连通性/翻译/释义/缓存/降级
```

单元测试使用临时库（`READWISE_DB` 环境变量），不会动 `data/readwise.db` 里的真实数据。

## 与开题报告的差异

开题报告里写的技术栈是 FastAPI + spaCy + ECDICT。实际交付环境没有网络、也不允许安装依赖，所以做了两处等价的本地化，接口契约不变：

| 报告 | 实现 | 说明 |
|---|---|---|
| FastAPI + Uvicorn | 标准库 `http.server` + 自写路由 | 路由表、REST/JSON 契约、分层结构与报告一致；换成 FastAPI 只需替换 `server.py` 这一个文件（每个 handler 都是一行注册） |
| spaCy + ECDICT | 规则引擎 + 内置 1748 词库，两者均可插拔 | spaCy/ECDICT 的接入点已预留：装上即自动切换，对应报告里「能力层可替换」的设计 |

## 已知限制

- 内置词库 1748 词，实测对普通新闻/科普文章覆盖 90–96%；**词库外的词（人名、地名、专业术语、生僻词）在有 API Key 时会自动用大模型补一条释义并缓存**，没有 Key 时退回「词缀拆解 + 近形词」提示。
- 未配置大模型时，句子卡退化为逐词直译（机械但可用），AI 语境释义按钮会提示「尚未配置大模型」。
- 词性判定是规则版，多义词在脱离上下文时可能给出首选义；中文释义取词库首义。
- 单机单人设计：无账号、无多端同步。

## 数据与隐私

- 文章、查询记录、生词本全部存在本地 `data/readwise.db`（SQLite），不上传任何服务器。
- 调用大模型时只发送**选中的句子或单词**，不发送整篇文章；接口密钥保存在本地数据库里，`GET /api/settings` 只返回 `key_set: true`，不回传密钥。
- `.gitignore` 已排除 `data/*.db`、`data/*.db-wal`、`data/*.csv`：**不要把数据库和你的 API Key 提交到仓库**。想清空本地数据，删掉 `data/readwise.db*` 即可。

## License

[MIT](LICENSE) · 词库数据来自 [ECDICT](https://github.com/skywind3000/ECDICT)（供学习使用）。

