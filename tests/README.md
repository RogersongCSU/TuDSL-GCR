# Running the regression tests

From the repository root, run the following command after installing the dependencies.

```sh
python -m unittest discover -s tests -v
```

No input files or model credentials are needed. Tests build the synthetic cases in memory with the generator’s default seed. One test runs the command-line generator in a temporary directory, verifies a single SHA-256 digest covering all 90 cases and the manifest, then discards the temporary files. No test writes the cases into the checkout.

`reference_values.py` records expected software outputs from the frozen implementation evaluated on synthetic inputs. It contains numerical values, check statuses and hashes. It contains no design records or measured field values.

| Test | Verification |
| --- | --- |
| Two-mesh structural response | All 14 check outcomes, displacement in m, shotcrete compressive stress in Pa and steel normal stress in Pa, at 96 and 192 requested elements. A relative tolerance of `1e-6` allows for floating-point variation. |
| Native and two-proposal searches | Order and number of evaluated candidates, final selection and terminal status. SHA-256 hashes use sorted, compact UTF-8 JSON with no ASCII escaping. |
| Terminal fallback | A near-threshold synthetic input exercises both meshes. The revised candidate passes on the search mesh and fails on the terminal mesh. The test checks that the independently passing anchor is restored. |

Other tests check schema behavior, sampling strata, nominal-load branches, construction failures, unknown inputs, absent steel, budget enforcement and simple analytical frame responses.
