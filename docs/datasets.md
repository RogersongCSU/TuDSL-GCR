# Generating synthetic test inputs

This code-only release contains no case files or manifest. From the repository root, run `python tools/generate_cases.py` to generate 90 distinct conditions and their manifest under `generated/`. Each case gets two algorithmic candidate proposals, so the checker and joint repair can be exercised offline. Neither proposal is an observed design, a model response or a ground-truth label. The paper used repeated model calls per condition. These local inputs support software testing.

| Generated directory | Use | Construction | Files created |
| --- | --- | --- | ---: |
| `generated/method30/` | Compare workflows on a common fixed-depth set | Five rock-class/cover combinations, six openings each | 30 |
| `generated/robustness60/` | Exercise the checker over cover regimes and around the pressure-branch boundary | Three rock classes, four cover regimes, five conditions per combination | 60 |

After generation, `generated/manifest.json` lists every local case ID by stratum and records the seed and generator version. The two directories contain different openings. Each cohort can be used on its own.

## Fixed-depth cohort

| Rock class | Cover (m) | Number of sections |
| --- | ---: | ---: |
| III | 250 | 6 |
| IV | 35 | 6 |
| IV | 250 | 6 |
| V | 25 | 6 |
| V | 220 | 6 |

Within each row, a Latin hypercube samples the internal width over 12.0–12.4 m and internal height over 9.2–9.5 m. Each dimension is divided into six equal bins. One interior point is drawn per bin and the order of each dimension is shuffled separately. The resulting width–height pairs are new draws from the stated study envelope.

## Stratified cover cohort

The public generator calculates the relaxation height `hq` and the deep-cover threshold `hp` from the same internal width used by the nominal load function. With rock class number `s` equal to 3, 4 or 5 and input internal width `B` in metres, `hq = 0.45 × 2^(s−1) × [1 + 0.1 × (B−5)]`. The multiplier `hp / hq` is 2 for Class III and 2.5 for classes IV and V. Both heights are expressed in metres. Repairing a proposal leaves the ground and opening unchanged.

| Cover regime in manifest | Cover depth H | Cases per class |
| --- | --- | ---: |
| `low_cover` | 0.40 hq to 0.90 hq | 5 |
| `transition` | 1.05 hq to 0.85 hp | 5 |
| `near_boundary` | 2 draws between 0.95 hp and 1.00 hp, 3 draws between 1.001 hp and 1.05 hp | 5 |
| `deep` | 100–300 m, with H > hp | 5 |

Each of the four regimes is represented for each rock class. The bands follow the sampling structure of the cross-model study. For this public cohort, width and height are sampled afresh over the same bounds as the fixed-depth set. Those bounds are a declared choice for this release. Very shallow examples and the samples close to the branch boundary are useful for testing numerical branches. They do not establish whether drill-and-blast excavation is appropriate for those conditions.

## Contents of each file

| Field | Meaning |
| --- | --- |
| `case_id` | Synthetic ID matching the filename |
| `inputs` | Rock class, cover, internal width and height, section family and assumed dry groundwater condition. The descriptive cover class is computed from H > hp. |
| `physics_assumptions` | Synthetic rock unit weight and explicit copies of cover and opening dimensions used by the 2D checker. Other ground and construction fields preserve the case input structure. |
| `initial_design` | Programmatically generated candidate used as the starting design |
| `supplementary_design` | A second programmatically generated proposal. The joint-repair interface uses the supplementary lining thickness and excavation method as described in [repair.md](repair.md). |

The generator samples unit weight in kN/m³ within 23.5–25.5 for III, 22.0–24.5 for IV and 20.5–23.0 for V. The bounds and all other sampled material and support choices are illustrative assumptions. The extra modulus, Poisson ratio, cohesion, friction/dilation angle, initial stress coefficients, advance and bench values are context fields. The released arch solver does not use them to calibrate rock reaction or simulate excavation stages. Values for the two proposals are drawn from the grade-dependent options in [generate_cases.py](../tools/generate_cases.py). No project records are read to set the values. Pre-support dimensions describe nominal candidate components. The example nominal overlap is length minus longitudinal spacing, without an angle projection. No interaction with these components is solved by the 2D arch model.

With the default seed, 15 of the 90 initial proposals explicitly omit steel ribs. Another 18 initial proposals have shotcrete 30 mm thinner than the rib depth plus the assumed 60 mm cover, which exercises the geometric-fit check. An initial proposal may satisfy the transport schema and fail an engineering check. 

## Generate and verify

Run from the repository root. The generator uses the Python standard library and makes no network requests.

```bash
# Generate or verify one case only. No manifest is created.
python tools/generate_cases.py --case SYN30-002
python tools/generate_cases.py --case SYN30-002 --check

# Generate locally, then verify the files and manifest without writing.
python tools/generate_cases.py
python tools/generate_cases.py --check

# Use a separate output directory for another seed.
python tools/generate_cases.py --seed 8129 --output alternative
python tools/generate_cases.py --seed 8129 --output alternative --check
```

The single-case command writes `generated/method30/SYN30-002.json`. It matches that case in the full run with the same seed. IDs range from `SYN30-001` through `SYN30-030` and `SYN60-001` through `SYN60-060`. With `--case`, checking reads only the selected file.

The default seed is **437219**. Use an empty destination for a fresh experiment. Reusing a destination overwrites files of the same generated names. The generator leaves unrelated files in place. Named random streams separate the two cohorts, the opening dimensions, the ground assumptions and each proposal. The full verification compares the entire expected file set against its canonical UTF-8/LF bytes, including the manifest and any unexpected JSON files inside the cohort directories. A different seed retains the stratification and produces different fixture values. Pass rates calculated on these files describe this synthetic set only.
