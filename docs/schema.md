# TuDSL data contract

A public case contains one set of tunnel conditions and two synthetic proposals. Each proposal is a TuDSL design with 18 required top-level fields. Conditions can be held fixed while the two proposals are evaluated or combined. The case format includes no field for an observed design, output label, or known correct answer.

## Schema files

| File in `schemas/` | What it validates |
| --- | --- |
| `tudsl.schema.json` | The TuDSL-2B-1.0 transport contract exported from the research implementation. Field names, Chinese field descriptions, types, units, required keys and nullability are preserved. |
| `tudsl.engineering.schema.json` | The transport contract plus the two catalogues used for generation and checking. Shotcrete grades are C20, C25, C30, C35 and C40. Modelled steel sections are I16, I18, I20a and I20b. Both fields can be unknown, and steel arches can be explicitly absent. |
| `case.schema.json` | The public fixture format, including the conditions, units and both proposals. It uses the transport contract so an out-of-catalogue string can reach the engineering checks and be reported there. |

All three schemas use JSON Schema Draft 2020-12. Keep the files together when using a validator that resolves references relative to the schema file. The included Python validator resolves the references locally.

## The 18 design fields

| Fields | Interpretation and units |
| --- | --- |
| `support_type`, `rock_grade` | Synthetic proposal designation and rock mass class. The identifier does not identify a tunnel. |
| `shotcrete_grade`, `shotcrete_thickness` | Initial shotcrete strength grade and thickness in mm. |
| `bolt_type`, `bolt_diameter`, `bolt_length`, `bolt_spacing` | Systematic bolt type, diameter in mm, length in m, and separate circumferential and longitudinal spacings in m. |
| `steel_arch_type`, `steel_arch_spacing` | Steel section and longitudinal spacing between frames in m. |
| `secondary_lining_grade`, `secondary_lining_thickness` | Secondary lining strength grade and thickness in mm. |
| `invert_type`, `invert_grade`, `invert_thickness` | Invert type, strength grade and thickness in mm. |
| `excavation_method` | Proposed excavation method. The original contract uses Chinese category labels. |
| `mesh` | Bar diameter in mm, two independent mesh spacings in m and an integer layer count. |
| `pre_support` | Three-state presence decision and component list. Each component carries a type, location and design parameters. Diameters and wall thicknesses use mm. Lengths, spacings and overlap use m. Angles use degrees. |

Every defined object must contain its specified keys. Unknown values use JSON `null`. A missing key, an extra key or a zero substituted for a positive unknown thickness is invalid. For example, `"shotcrete_thickness": null` is valid in transit and will be flagged as incomplete during assessment.

The legacy string `none_explicit_in_source` is an explicit absence decision for steel arches or the invert. For a synthetic candidate it describes only the proposal. With this value, the associated arch spacing or the invert grade and thickness should be null. For advance support, `{"present": false, "components": []}` records an explicit decision to omit it. An unknown decision remains null. Consistency between these fields is checked during engineering assessment.

## Public case inputs

| Member | Meaning |
| --- | --- |
| `case_id` | Synthetic identifier such as `SYN30-001` or `SYN60-001`. |
| `inputs` | Rock mass class, section family, cover class, inner dimensions, burial depth and the declared dry-ground assumption. |
| `physics_assumptions` | Numerical assumptions with explicit units in the case schema. Width, height and depth are repeated to mirror the research interface. The checker detects contradictory values. Several parameters provide context and do not enter the reduced 2D equations. |
| `initial_design`, `supplementary_design` | Two synthetic TuDSL objects supplied to repair. Either can fail an applicable check. |

Project names, chainage, source pages, retrieval records and response metadata are outside the public envelope. TuDSL includes free text, particularly the proposal designation, component location and notes. The schema cannot anonymise new text supplied by a user.

## Validate a case

From the repository root, generate an input with `python tools/generate_cases.py --case SYN30-001`, then run `python -m tudsl validate generated/method30/SYN30-001.json`. This verifies the case structure. Use the engineering check command to evaluate completeness, component dependencies and the implemented numerical checks.

To inspect the narrower material catalogue for one design in Python, use the following from the repository root.

```python
from tudsl.validation import read_json, validate_design

case = read_json("generated/method30/SYN30-001.json")
validate_design(case["initial_design"], engineering=True)
```

The function raises `ValueError` when a field falls outside the selected contract. A schema-valid design can still be incomplete, mechanically infeasible, or outside the assumptions of the reduced model.
