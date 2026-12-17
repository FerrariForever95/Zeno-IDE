import unittest
from zenblocks.block_registry import BlockRegistry
from zenblocks.block_graph import BlockGraph
from zenblocks.block_types import Block
from zenblocks.layout_engine import LayoutEngine

class TestMathSystem(unittest.TestCase):
    def test_math_add_layout(self):
        graph = BlockGraph()
        add = Block("math_add") # +
        n1 = Block("math_number", label="10")
        n2 = Block("math_number", label="20")
        
        graph.add_block(add)
        graph.add_block(n1)
        graph.add_block(n2)
        
        # Connect: n1 and n2 into add
        add.inputs["0"] = n1.id
        add.inputs["1"] = n2.id
        n1.parent = add.id
        n2.parent = add.id
        
        add.position = (0, 0)
        LayoutEngine.calculate_dimensions(graph)
        
        # add shape: (n1) + (n2)
        # n1 width ~ 2 chars (16) + Padding (26)
        # n2 width ~ 2 chars (16) + Padding (26)
        # add width = 10 + n1_w + 8 + label_w(+) + 8 + n2_w + 10
        # add width = 10 + 26 + 8 + 8 + 8 + 26 + 10 = 96 approx
        
        self.assertGreater(add.size[0], 80)
        
        # Check positions
        self.assertEqual(n1.position, (10, 0))
        # n2 should be at 10 + n1_w + 8 + 8 + 8
        expected_n2_x = 10 + n1.size[0] + 8 + 8 + 8
        self.assertEqual(n2.position[0], expected_n2_x)

    def test_math_nesting(self):
        # (10 + 20) * 30
        graph = BlockGraph()
        mul = Block("math_mul")
        add = Block("math_add")
        n1 = Block("math_number", label="10")
        n2 = Block("math_number", label="20")
        n3 = Block("math_number", label="30")
        
        for b in [mul, add, n1, n2, n3]: graph.add_block(b)
        
        add.inputs["0"] = n1.id
        add.inputs["1"] = n2.id
        n1.parent = add.id
        n2.parent = add.id
        
        mul.inputs["0"] = add.id
        mul.inputs["1"] = n3.id
        add.parent = mul.id
        n3.parent = mul.id
        
        mul.position = (0, 0)
        LayoutEngine.calculate_dimensions(graph)
        
        # mul should be wider than add
        self.assertGreater(mul.size[0], add.size[0])
        # n3 position depends on add width
        expected_n3_x = 10 + add.size[0] + 8 + 8 + 8
        self.assertEqual(n3.position[0], expected_n3_x)

    def test_math_random(self):
        # random (min) (max)
        graph = BlockGraph()
        rnd = Block("math_random")
        n1 = Block("math_number", label="1")
        n2 = Block("math_number", label="10")
        
        for b in [rnd, n1, n2]: graph.add_block(b)
        rnd.inputs["0"] = n1.id
        rnd.inputs["1"] = n2.id
        
        rnd.position = (0, 0)
        LayoutEngine.calculate_dimensions(graph)
        
        # Standard layout: label("random") Input0 Input1
        label_w = 6 * 8 # random
        self.assertGreater(n1.position[0], label_w)
        self.assertGreater(n2.position[0], n1.position[0] + n1.size[0])

if __name__ == '__main__':
    unittest.main()
