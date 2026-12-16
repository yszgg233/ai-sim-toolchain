# ai-sim-toolchain — AI 辅助 COMSOL 仿真工具链

**证据优先（evidence-first）的 COMSOL Multiphysics 模型检查、审计与探针工具**：
离线解析 `.mph` 存档（ZIP 内的 `modelinfo.xml` / `dmodel.xml`），基于规则输出
带证据的审计结论；可选通过 MPh（COMSOL Python API）做**只读**在线数值复核。
专为 AI agent 与工程师的"先验证、后下结论"工作流设计。

- **核心零依赖**：解析/搜索/审计只用 Python 标准库（≥3.10）。
- **MPh 可选**：在线探针需要 COMSOL（商业/学术许可）+ `pip install MPh`；
  不装也完全不影响离线功能与测试。
- **只读原则**：任何子命令都不会修改你的 `.mph` 文件。

---

## 为什么需要它

模型文件名、界面标签、截图和"印象"都不可靠——它们可能与模型树内容不一致。
本工具链把"模型到底配置了什么物理"变成**可提取、可复现的证据**：

- 特征树里每个特征的 `op`/`tag`/参数/选择覆盖/启用状态；
- 全文检索命中（默认排除容易误导的 `savepoint*.xml`）；
- 期望校验（必须有什么、绝不能有什么）给出带证据行的 PASS/FAIL 与退出码。

## 功能

| 子命令 | 功能 | 需要 COMSOL？ |
| --- | --- | --- |
| `inspect` | 解析 `.mph`：版本、物理接口/特征树、全局参数、材料、几何、网格、研究步骤、求解器；输出 Markdown 或 JSON | 否 |
| `search` | 对存档内文本成员做正则检索（带成员名+行号；savepoint 默认排除） | 否 |
| `audit` | 规则审计 + 期望校验（`--expect-physics` / `--forbid-op` / `--require-feature`），带证据行与退出码（失败=2） | 否 |
| `probe` | 经 MPh 活体加载模型：物理特征/选择、材料、网格统计、体积/变量积分/极值求值（只读，临时求值特征用后即删） | **是** |

配套文档与模板：

- `docs/ai_workflow.md` — AI agent 证据优先审计工作流与十大陷阱；
- `docs/validation_checklist.md` — 通用仿真验证清单；
- `prompts/model_audit_prompt.md` — 可复用的模型审计提示词模板；
- `examples/` — 针对合成夹具的示例脚本与 MPh 探针模板。

## 安装

```bash
# 方式一：可编辑安装（推荐）
pip install -e .            # 仅离线功能
pip install -e ".[mph]"     # 另装 MPh（在线探针；COMSOL 需自有许可）

# 方式二：免安装，直接在仓库根目录运行
python -m mph_agent --help
```

要求 Python ≥ 3.10。开发/测试依赖：`pip install -e ".[dev]"`（pytest）。

## 快速上手（用自带合成夹具，无需 COMSOL）

仓库自带一个**手写的最小合成 `.mph`**（`tests/fixtures/synthetic_model.mph`，
仅用于测试与演示，不含任何真实模型数据）：

```bash
python -m pytest -q                                  # 45 项测试全部离线可过
python -m mph_agent inspect tests/fixtures/synthetic_model.mph
python -m mph_agent search  tests/fixtures/synthetic_model.mph "tag=\"tds\""
python -m mph_agent audit   tests/fixtures/synthetic_model.mph \
    --expect-physics tds --forbid-op adsorption --require-feature NoFlux --physics tds
echo $?                                              # 0=通过, 2=有期望校验失败
python examples/example_inspect.py                   # Python API 示例
```

> 上面的命令使用 POSIX shell 语法（bash / Git Bash / WSL），包括 `\` 续行和
> `echo $?` 查看退出码。Windows 下的等价写法：
>
> - **PowerShell**：续行用反引号 `` ` ``（放在行尾）；退出码用 `$LASTEXITCODE`
>   （如 `python -m mph_agent inspect tests/fixtures/synthetic_model.mph; $LASTEXITCODE`）。
> - **cmd**：续行用 `^`（放在行尾）；退出码用 `echo %ERRORLEVEL%`。

对你自己的模型（离线部分同样不需要 COMSOL）：

```bash
mph-agent inspect your_model.mph --out report.md
mph-agent audit your_model.mph --expect-physics tds --forbid-op adsorption
```

在线探针（需要 COMSOL + MPh；`COMSOL_ROOT` 等环境按 MPh 文档配置）：

```bash
mph-agent probe your_model.mph --physics tds --variables c1 c2 --times 0 1 --domains 1 2
```

## 架构

```
mph_agent/
├── mph_archive.py   # .mph(ZIP) 只读解析：modelinfo/dmodel 流式 iterparse，
│                    #   特征树/参数/选择/研究/求解器摘要 + Markdown 渲染 + 检索
├── audit.py         # 规则审计：清点、禁用状态、选择覆盖告警、参数扫描、期望校验
├── probe_mph.py     # 可选在线探针：MPh 懒加载，标签自动发现，逐项容错
├── cli.py           # argparse 子命令；退出码 0/1/2
└── __main__.py      # python -m mph_agent
```

设计要点：

- **流式解析**：`dmodel.xml` 用 `iterparse` + 标签栈流式处理，元素即用即清，
  大文件不必整棵树进内存。
- **只读**：全程 `zipfile` 只读打开；probe 只在会话内创建/删除临时求值特征。
- **诚实输出**：`savepoint*.xml` 默认忽略并在使用报告中注明；"选择无实体
  列表"按 COMSOL 约定报告为"默认全选"而非"空选择"；参数扫描只作提示
  （informational），不代替人工判断。

## 案例框：标签与内容的落差（已匿名化）

> 某个 `.mph` 模型，其**文件名与标题**都含有"界面吸附"字样，直觉上会被
> 当作吸附模型。但离线解析 `dmodel.xml` 后发现：特征树中**没有任何**
> Adsorption / Reaction / Surface Reactions 特征或相关非零参数——唯一物理
> 接口是稀物质传递（tds），且对流速度被显式设为 0、迁移关闭，实际只有
> 扩散。更具迷惑性的是：`savepoint*.xml` 的内置变量元数据里出现了吸附类
> 变量名（未配置特征时恒为 0），全文检索容易据此误判"有吸附"。
> 本工具的对策正是针对这类落差：审计默认**忽略 savepoint**、`--forbid-op`
> 只认特征树中实际配置的特征、所有结论强制附证据行。

## 局限（请诚实阅读）

- 解析器针对 COMSOL 6.x 系列 `.mph` 的 XML 结构（`ModelNode`/`Physics`/
  `PhysicsFeature`/`selection`/`entityFlags` 等）编写；其他大版本或特殊
  模型可能出现未覆盖的标签，输出会缺失对应节而不是报错——请抽查核对。
- 审计是**规则启发式**：能发现"配置了什么/没配置什么"，不能判断物理建模
  对错；参数扫描的零值/占位值提示需要人工确认意图。
- 选择覆盖告警基于 XML 编码约定（"无实体列表=默认全选"），个别复杂选择
  （显式对、网格剩余选择等）请以在线探针或 GUI 为准。
- `probe` 依赖本机 COMSOL 与 MPh 版本兼容；失败信息会原样返回。
- Windows GBK 控制台/管道下，Markdown 报告中的部分非 ASCII 符号可能显示为乱码；
  建议设置 `PYTHONIOENCODING=utf-8`，或用 `--out report.md` 写 UTF-8 文件
  （`--json` 输出为纯 ASCII，不受影响）。
- 本工具**不是求解器**，不做网格无关性/守恒性判定本身——它提供证据，
  判定遵循 `docs/validation_checklist.md` 由人（或 agent）完成。

## 来源与致谢（Provenance）

本仓库由作者私有的 COMSOL 分析脚本（`.mph` XML 提取脚本与一系列 MPh 探针
脚本）及模型交接/验证文档**泛化、改写、匿名化**而来：去除了全部硬编码路径、
模型专名、个人标识与未发表研究数据，重写为通用工具与文档；测试夹具为手写
合成数据。仓库中**不包含**任何真实模型文件、结果数据或图表。

COMSOL Multiphysics 是 COMSOL 公司的注册商标/专有软件，本项目与其无隶属
关系；使用在线探针功能需你自有合规许可。

相关但独立的项目：[comsol-dual-machine-kit](https://github.com/yszgg233/comsol-dual-machine-kit)（同一作者）
负责双机 COMSOL 任务调度，本仓库则专注于模型内容的检查与审计。

## 反馈与贡献（Contributing）

- Bug 反馈 / 功能建议：[GitHub Issues](https://github.com/yszgg233/ai-sim-toolchain/issues)
- 附上模型相关信息前请**先脱敏**（仓库政策：不包含任何真实模型数据）。
- 提交 PR 前请先在本地运行 `python -m pytest -q`，确认全部测试通过。

## 许可

[MIT](LICENSE) — Copyright (c) 2026 yszgg233

---

## English Overview

**ai-sim-toolchain** is an evidence-first toolkit for inspecting, auditing and
probing COMSOL Multiphysics `.mph` models, built for AI agents and engineers
who verify before concluding.

- **Offline core (stdlib only, Python ≥ 3.10):** `inspect` parses the `.mph`
  ZIP (`modelinfo.xml` + `dmodel.xml`, streamed) into a physics/feature/
  parameter/selection/study/solver summary (Markdown or JSON); `search`
  regex-searches text members with entry+line evidence (savepoints excluded
  by default because their built-in variable metadata can mention features
  that are *not* configured); `audit` runs rule-based checks plus expectation
  checks (`--expect-physics`, `--forbid-op`, `--require-feature`) that emit
  evidence lines and exit code 2 on failure.
- **Optional live probes:** `probe` (needs COMSOL + [MPh](https://mph.readthedocs.io))
  loads the model read-only, discovers components/physics/datasets/meshes
  automatically, and evaluates volumes, variable integrals and extremes at
  given times/domains; temporary evaluation features are removed afterwards.
- **Tests & fixture:** the test suite (45 tests) runs entirely offline against
  a small handwritten *synthetic* `.mph` fixture — no real model data.
- **Docs:** `docs/ai_workflow.md` (evidence-first playbook + pitfalls),
  `docs/validation_checklist.md` (generic validation checklist),
  `prompts/model_audit_prompt.md` (reusable audit prompt), `examples/`.
- **Provenance:** adapted and anonymized from the author's private COMSOL
  analysis/probe scripts; contains no unpublished research data. Related but
  distinct: [comsol-dual-machine-kit](https://github.com/yszgg233/comsol-dual-machine-kit)
  (same author) handles two-machine COMSOL job dispatch, while this repo
  focuses on model content inspection and audit.
- **Contributing:** open an [Issue](https://github.com/yszgg233/ai-sim-toolchain/issues)
  (desensitize any model info first — no real data in this repo); run
  `python -m pytest -q` before submitting a PR.
- **License:** MIT. COMSOL is proprietary software; live probing requires
  your own valid license.