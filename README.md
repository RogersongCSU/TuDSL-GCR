# TuDSL-GCR

The TuDSL JSON Schema and Python implementation of two-dimensional arch screening and joint repair for tunnel support proposals. This repository contains no pre-generated case inputs. Tests construct their synthetic inputs locally. [中文使用说明](README.zh-CN.md)

## Run one example

From the repository root, run the following commands in a Python 3.12 or 3.13 environment. After dependency installation, the workflow runs offline with no model service or external solver.

```shell
python -m pip install -r requirements.txt
python tools/generate_cases.py --case SYN30-002
python -m tudsl check generated/method30/SYN30-002.json
python -m tudsl repair generated/method30/SYN30-002.json --out outputs/repair.json
```

The generator writes only the requested case. It starts with an I16 rib in 190 mm of shotcrete. The cover check fails. The repaired design has 220 mm of shotcrete and passes the independent assessment at 192 nominal elements. The report shows each candidate and the results of all 14 checks. Use a fresh output filename for each saved report.

## Tests and optional batch

Run `python -m unittest discover -s tests -v` directly from a clean checkout. To generate both the 30- and 60-case suites locally, run the following separately.

```shell
python tools/generate_cases.py
python tools/generate_cases.py --check
python -m tudsl validate generated
python -m tudsl batch generated --out outputs/batch.json
```

The generator and its default seed are public. Generated inputs and reports are excluded from Git by default.

## Contents

| Directory | Contents |
| --- | --- |
| [schemas](schemas/) | The 18-field design schema, material and steel-rib categories, and input format. |
| [tudsl](tudsl/) | Plane-frame solver, engineering checks and joint repair. The default budget is 11 complete 96-element candidate checks, with independent 192-element assessments. |
| [tools](tools/) | Generator of synthetic conditions and rule-based candidate designs. |
| [tests](tests/) | Tests of the schema, sampling, mechanics and design selection. |
| [docs](docs/) | [Field definitions](docs/schema.md), [arch model](docs/arch.md), [joint repair](docs/repair.md), [sampling design](docs/datasets.md) and [expected results](docs/verification.md). |

The synthetic examples test the software. The study's original experimental data, historical LLM proposals, tunnel records and 3D simulation files are outside this release. The generator does not reproduce the manuscript's reported pass rates. A passing result establishes only that the implemented checks passed under the supplied assumptions.
