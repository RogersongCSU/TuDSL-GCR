# TuDSL-GCR 校核与联合修复代码

本仓库提供 TuDSL 的 18 字段 JSON Schema、二维拱架 Python 校核程序和联合修复程序。仓库中没有预先生成的 30 组或 60 组算例输入。读者可以只生成一个算例，运行自动化测试也无需下载数据。

## 运行一个示例

进入本文件所在目录，在 Python 3.12 或 3.13 环境下执行以下命令。安装依赖后即可离线运行，无需模型 API 密钥或 COMSOL。

```shell
python -m pip install -r requirements.txt
python tools/generate_cases.py --case SYN30-002
python -m tudsl check generated/method30/SYN30-002.json
python -m tudsl repair generated/method30/SYN30-002.json --out outputs/repair.json
```

示例的 I16 钢拱架高 160 mm，初始喷层厚 190 mm，容不下模型要求的两侧保护层。修复后喷层厚度为 220 mm，方案通过 192 单元复核。报告保留每次尝试的候选方案、改动字段和 14 项校核结果。

## 测试与批量运行

运行 `python -m unittest discover -s tests -v` 即可检查程序。需要两套完整的演示算例时，再执行以下命令。

```shell
python tools/generate_cases.py
python tools/generate_cases.py --check
python -m tudsl validate generated
python -m tudsl batch generated --out outputs/batch.json
```

默认种子和生成规则均已公开，读者可以重建 90 组软件测试输入。`generated/` 与 `outputs/` 已加入 Git 忽略列表。两份候选方案由程序规则生成。论文原始实验输入、大模型历史输出、工程设计资料和三维施工模型均未随本仓库发布，不能用这里的生成器直接复现论文所报的通过率。

说明文档包括[字段与单位](docs/schema.md)、[拱架模型及检查项](docs/arch.md)、[联合修复](docs/repair.md)、[合成算例生成方法](docs/datasets.md)和[软件验证结果](docs/verification.md)。
