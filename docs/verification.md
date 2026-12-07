# Verifying a local run

These reference totals come from running the generator with seed 437219, two rule-generated proposals per input, an empty retrieval context and the default budget of 11. Counts use the independent nominal 192-element assessment. The release contains the code to generate the inputs locally. It includes no pre-generated inputs or result files.

| Public suite | Cases | Initially passing | Passing after workflow | Failing after workflow | Unevaluated after workflow |
| --- | ---: | ---: | ---: | ---: | ---: |
| `method30` | 30 | 8 | 24 | 6 | 0 |
| `robustness60` | 60 | 22 | 56 | 4 | 0 |

Run from the repository root after installing the dependencies.

```bash
python tools/generate_cases.py
python tools/generate_cases.py --check
python -m tudsl batch generated/method30
python -m tudsl batch generated/robustness60
```

Use the batch option `--out` with a new filename to retain one result per local input, including both initial and final statuses. A final `FAIL` is a legitimate test outcome. The counts apply to this seed and this workflow and do not measure LLM performance.

## Numerical and search comparisons

- `SYN60-045` exercises a steel-supported section that fails the concrete compression check. The regression compares the 14 check statuses, peak concrete compression, peak steel stress and maximum displacement on both meshes against values from the research implementation.
- `SYN30-027` exercises coordinated changes to the support. The public workflow starts from a design that fails on the fine mesh, evaluates seven candidates on the coarse mesh and returns a design that passes fine-mesh assessment. The test checks the sequence of candidates and the final design against the research workflow fed the same synthetic proposals with no retrieval records.
- Separate tests cover missing load inputs, absent steel, insufficient cover, load branches and the return to an initially passing design after a changed candidate fails the finer-mesh check. Frame tests also compare displacements and reactions against analytical beam solutions.

For detailed results, run `python -m unittest discover -s tests -v`. After local generation, `python tools/generate_cases.py --check` compares the local inputs and manifest with their expected bytes. Supply the same `--seed` and `--output` for a custom run. Full solver reports contain per-run timestamps, evaluation identifiers and timings. Compare statuses, changed fields, the trace of candidate designs and physical responses instead of comparing raw report bytes.
