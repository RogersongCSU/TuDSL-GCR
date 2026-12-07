"""Analytical checks for the frame elements and unilateral foundation."""

import unittest

import numpy as np

from tudsl.arch import ABSENT, recover_response, section_properties, solve_frame


class FramePhysicsTests(unittest.TestCase):
    def setUp(self):
        self.section = section_properties(
            {
                "shotcrete_thickness": 250,
                "shotcrete_grade": "C30",
                "steel_arch_type": ABSENT,
            }
        )

    def test_axial_bar(self):
        length, force = 3.0, 9000.0
        sec = self.section
        result = solve_frame(
            [[0, 0], [length, 0]],
            sec["EA_N"],
            sec["EI_Nm2"],
            [[0, 0]],
            nodal_loads=[[0, 0, 0], [force, 0, 0]],
            fixed_dofs=[(0, 0), (0, 1), (0, 2), (1, 1), (1, 2)],
        )
        self.assertAlmostEqual(result["u"][1, 0] / (force * length / sec["EA_N"]), 1)

    def test_distributed_load_and_contact(self):
        length, q, count = 4.0, 1200.0, 8
        sec = self.section
        nodes = np.column_stack(
            [np.linspace(0, length, count + 1), np.zeros(count + 1)]
        )

        def beam(load):
            return solve_frame(
                nodes,
                sec["EA_N"],
                sec["EI_Nm2"],
                np.tile([0, load], (count, 1)),
                normals=np.tile([0, 1], (count + 1, 1)),
                spring_coefficients=np.full(count + 1, 1.5e7),
            )

        free = beam(-q)
        self.assertFalse(free["active_spring_nodes"])
        response = recover_response(free, sec)
        expected = 5 * q * length**4 / (384 * sec["EI_Nm2"])
        self.assertAlmostEqual(response["displacement_m"] / expected, 1)
        self.assertAlmostEqual(
            max(map(abs, response["actions"]["M_Nm"])) / (q * length**2 / 8), 1
        )
        for reaction in free["fixed_reactions"][[0, -1], 1]:
            self.assertAlmostEqual(reaction / (q * length / 2), 1)
        in_contact = beam(q)
        self.assertTrue(in_contact["active_spring_nodes"])
        self.assertLess(recover_response(in_contact, sec)["displacement_m"], expected)


if __name__ == "__main__":
    unittest.main()
