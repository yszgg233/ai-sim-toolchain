# Examples

本目录的示例默认操作仓库自带的**合成**测试夹具
`tests/fixtures/synthetic_model.mph`（手写的最小 COMSOL 风格模型，不含任何
真实研究数据），因此可以在没有 COMSOL 的机器上直接运行。

## 1. 离线解析 + 审计（无需 COMSOL）

```bash
# 在仓库根目录
python examples/example_inspect.py
```

脚本演示：

- 用 `mph_agent.inspect_model()` 解析 `.mph`（ZIP 只读）；
- 打印物理接口 / 特征树 / 参数 / 研究步骤摘要；
- 运行 `mph_agent.audit.audit()` 的期望校验（存在 tds 接口、不存在
  adsorption 特征）并输出 PASS/FAIL；
- 把 Markdown 报告写到临时目录（示例不污染仓库）。

## 2. CLI 等价操作

```bash
python -m mph_agent inspect tests/fixtures/synthetic_model.mph
python -m mph_agent search  tests/fixtures/synthetic_model.mph "tag=\"tds\""
python -m mph_agent audit   tests/fixtures/synthetic_model.mph --expect-physics tds --forbid-op adsorption
```

## 3. 在线只读探针（需要 COMSOL + MPh）

`probe_template.py` 是通用模板：物理接口、组件、数据集、网格、几何标签全部
从加载的模型中**自动发现**，没有任何硬编码路径或域编号假设。

```bash
pip install -e ".[mph]"               # 在仓库根目录（本包未发布到 PyPI）
python examples/probe_template.py /path/to/your_model.mph --variables c1 c2 --times 0 1
```

也可以直接用 CLI（无需写脚本）：

```bash
python -m mph_agent probe /path/to/your_model.mph \
    --physics tds --variables c1 c2 --times 0 0.5 1 --domains 1 2 --cores 2
```

注意：

- 探针以**只读**方式使用 `.mph`：加载进 COMSOL 会话、查询、删除临时求值
  特征；文件本身不会被修改。
- 在线结果是"运行时状态"，可能与存档 XML 有差异（未保存的修改、内存求解
  状态），报告时注明来源。
- COMSOL Multiphysics 需要商业/学术许可；MPh 只是 Python 封装。