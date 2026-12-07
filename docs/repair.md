# Joint repair of a candidate support design

The release includes the joint section search used by the study workflow when its anchor requires repair. The search accepts an in-memory TuDSL design and a separate conditions mapping. Run the public workflow for the anchor and supplementary-proposal steps and the independent mesh check. The function below can also be used directly.

```python
from tudsl.repair import repair

conditions = {"inputs": case["inputs"], "physics_assumptions": case["physics_assumptions"]}
search = repair(case["initial_design"], conditions, budget=11)
selected = search["design"]
status = search["validation"]["status"]
used = search["complete_evaluations"]
```

Here `case` is a locally generated case loaded with `json.load`. The optional `references` argument defaults to an empty tuple. The generated fixtures have no project-specific retrieval records, learned priors or field observations. With empty references, the code uses its declared completion defaults and compares proposed section changes with the current candidate.

## From two proposals to a final design

`python -m tudsl repair` calls `tudsl.workflow.run_case`. First it assesses the initial proposal on both meshes. It then takes only `excavation_method` and `secondary_lining_thickness` from the supplementary proposal when the corresponding field is unlocked. The supplementary proposal's arch type, shotcrete and other support fields are never copied. The public workflow supplies no retrieval records or statistical priors.

If the initial design passes both assessments, all of its other support fields remain fixed. Any changed candidate must pass a new coarse check. Otherwise the joint search below can revise the support within the remaining budget. Its first evaluation is counted even when the selected candidate equals the initial design. The attempted final design receives a separate 192-element assessment. A candidate that fails this last check is replaced by the original design if the original passed at 192 elements. The report distinguishes this final fallback (`fallback_used`) from a catalogue choice made during the coarse search.

## How candidates are selected

1. The initial design is assessed once with all fourteen checks at a nominal resolution of 96 arch elements where calculable. The mesher can adjust the actual count to capture arc junctions and tangencies. Each previously unseen candidate assessed in this search consumes one budget unit. A check with missing physical inputs still consumes an evaluation even if no arch solve takes place.
2. For a failing design, the construction step can fill missing design fields, enforce dependencies and increase thickness to provide mesh or arch cover. With missing physical inputs and a construction conflict, a separate branch can propose a co-observed certified tuple from supplied references. This optional branch accepts the tuple only after the count of failed checks drops and the count of unevaluated checks does not increase. Without references the branch has no tuples. A design with zero failures and missing physics is preserved at this step.
3. With an available arch response, the search screens combinations of shotcrete grade (C20 through C40 in increments of five), shotcrete thickness (50–800 mm in 10 mm increments), arch section (absent, I16, I18, I20a, I20b), and longitudinal spacing. Default spacings are 0.50, 0.60, 0.75, 0.80, 1.00 and 1.20 m. The search can also include supplied seed, reference and locked spacings. It excludes combinations that violate the section construction checks, remove a proposed steel arch, or contradict an explicitly set section field in the conditions.
4. The algebraic screen uses the current axial-force and bending-moment arrays. It estimates the deformation utilization by scaling the current value by the ratio of current to proposed bending stiffness. Predicted utilizations determine whether a candidate meets a search margin. With the default material-selection rule, candidates within the margin are ranked using concrete area, steel area, reference distance and edit size. The candidate selected by the screen undergoes a fresh complete evaluation. The search adjusts its margin using previously observed prediction errors.
5. The default search treats a passing response with peak utilization at or below 0.98 as having the preferred numerical reserve. If a passing candidate was found after multiple evaluations and thickness is unlocked, up to two further trials refine shotcrete thickness within the remaining budget. Among passing candidates it prefers one meeting the reserve, then smaller thickness. If none passes, it returns the evaluated eligible candidate with the smallest total of failed and unevaluated checks, then the fewest unevaluated checks, then the smallest peak utilization.

The kernel is a bounded search. It does not guarantee global minimal material use, convergence to a passing design or compliance with all engineering requirements. Its catalogue, thresholds and defaults are model parameters of this research implementation.

## Reading the output

| Field | Interpretation |
| --- | --- |
| `validation.status` | Outcome of the selected 96-element assessment. Inspect all fourteen checks and their applicability. |
| `validation.F`, `validation.U` | Counts of failed and unevaluated checks. |
| `trace` | Ordered list of assessed designs with their origins and statuses. |
| `screening_events` | Algebraic catalogue-search records, including the number of combinations screened. |
| `complete_evaluations` | Count of full validator calls within this invocation. A surrounding workflow may use an additional anchor evaluation and a finer-mesh check. |
| `actual_structural_solves` | Sum of the validator's solve counters. Lack of inputs can prevent a solve. |

## Relationship to the research implementation

The four-field proposal generation, ranking, budget accounting, checked thickness refinement and optional certified-pair branch follow the research search kernel. Public modules use package-relative imports, a public version label and explicit checks on search arguments. The original data retrieval, experiment drivers and training documents are outside this release. Each generated candidate is synthetic. Running this workflow on it does not reproduce the manuscript's dataset-level pass rates.
