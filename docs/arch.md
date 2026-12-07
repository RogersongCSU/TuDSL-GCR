# Two-dimensional arch screening model

The model checks a one-metre longitudinal strip of initial support. It uses a plane Euler–Bernoulli frame with elastic shotcrete and optional embedded steel ribs. It is a numerical screen for studying candidate designs. A passing design satisfies the implemented checks for its supplied inputs. Field safety, code compliance, staged construction and three-dimensional ground–support interaction require separate assessment.

## Interfaces

`tudsl.validator.validate(design, conditions, n_elements=96)` runs the fourteen checks and returns individual statuses, limits, physical response and solver diagnostics. Pass the TuDSL design mapping first. The conditions may be the public case record or a flat mapping with the physical inputs. The assessor checks for conflicting independent declarations and reports blocked structural checks.

`tudsl.arch.solve_arch(conditions, design, n_elements=96, include_details=False)` is the lower-level solver. It takes conditions first. Use the assessor when a combined decision is required. The solver expects valid geometry, material data and lining system. With `include_details=True` it also returns mesh coordinates (m), displacements (m and radians), node normals and the contact iteration trace.

| Input | Unit or meaning in this model |
| --- | --- |
| `rock_grade` | III, IV or V |
| `inner_width_m`, `inner_height_m` | Width and height of the reference profile in metres |
| `burial_depth_m` | Depth of cover in metres |
| `gamma_r_kNm3` | Rock unit weight in kN/m³ |
| `lining_system` | Defaults to `composite`. The other supported value is `single`. |
| `shotcrete_grade`, `shotcrete_thickness` | C20, C25, C30, C35 or C40, and thickness in mm |
| `steel_arch_type`, `steel_arch_spacing` | I16, I18, I20a or I20b, and longitudinal centre spacing in m. Explicit absence uses `none_explicit_in_source` and null spacing. |
| `secondary_lining_thickness` | Thickness in mm. It offsets the reference profile to locate the initial support. The secondary lining contributes no frame stiffness. |

## Model and acceptance

The open frame follows the crown and foot arcs of a four-circle reference section. At the two feet both translations are restrained and rotation is free. Radial springs act only when the arch moves outward against the ground. The spring coefficients use grade-specific stiffness and tributary length. The frame carries its own weight and prescribed vertical and horizontal pressures. Cover depth selects one of three load branches. Site measurements, groundwater pressures, reinforcement bolt resistance and face effects are outside these equations.

Concrete area and inertia exclude the volume displaced by the embedded steel. Rib area and strong-axis inertia are distributed over the rib spacing. The code assembles axial and bending stiffness about the elastic neutral axis. An active-set iteration updates the unilateral springs. The solver recovers the largest translation magnitude and extreme normal stresses inside the elements as well as at their ends. The default nominal element count is 96. A 192-element request can be used for a separate assessment. Actual counts can differ because each arc is meshed separately and tangency points are retained.

| Checks | Decision |
| --- | --- |
| 1–2 | Assess raw TuDSL shape, applicable completeness, component dependencies and consistency with declared inputs. |
| 3–6 | Check minimum shotcrete grade C20, thickness 50 mm, mesh diameter 6 mm and layer-dependent thickness (80 mm for one layer or 150 mm for two). |
| 7–8 | Check the steel catalogue and available depth. Required cover is 40 mm on the rock side and 20 mm on the air side for composite lining, or 40 mm on each side for single lining. |
| 9–11 | Check computable four-circle geometry, nominal pressures and material properties. |
| 12–14 | Compare concrete compression, absolute steel normal stress and maximum displacement with the model's reference limits. The steel limit is 215 MPa. Reference displacements for grades III, IV and V are 20, 50 and 80 mm. |

Concrete tensile stress is reported as a diagnostic. It does not enter the fourteen-check decision. The code does not model concrete cracking, material plasticity, steel buckling, durability or structural failure outside the declared checks. An explicit absence of steel makes the relevant steel checks `NOT_APPLICABLE`. A missing input, unavailable response or solver failure can produce `NOT_EVALUATED`. Any failed check yields `FAIL` overall. In the absence of failures, any unevaluated check yields `NOT_EVALUATED`. Otherwise the result is `PASS`.

## Numerical verification

The public modules preserve the study implementation's material cards, geometry and load branches, stiffness assembly, active-set contact, within-element response recovery and check limits. Changes concern packaging, formatting, local schema loading and provenance text. Execution time, UUIDs, timestamps and source hashes can differ between runs or versions.

The analytical tests in `tests/test_frame_physics.py` check axial extension, the simply supported beam solution under uniform load, support reactions and unilateral contact. The following synthetic cases also permit direct numeric comparison against the research implementation. All use an 11.8 m × 9.05 m profile, 22.3 kN/m³ rock unit weight, 286 mm of C30 shotcrete, a 475 mm secondary lining and composite cover. Where present, rib spacing is 0.65 m. Values below are rounded and use 192 nominal elements.

| Grade | Depth (m) | Rib | Branch | Maximum displacement (mm) | Concrete compression (MPa) | Absolute steel stress (MPa) |
| --- | ---: | --- | --- | ---: | ---: | ---: |
| III | 2 | I16 | Shallow | 2.37590 | 3.32233 | 19.08307 |
| IV | 9 | Explicitly absent | Intermediate | 11.18082 | 15.85211 | — |
| V | 160 | I20a | Deep | 21.07272 | 29.52659 | 169.36288 |
