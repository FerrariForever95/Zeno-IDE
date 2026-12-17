import unittest
from zenblocks.block_types import Block
from zenblocks.block_registry import BlockRegistry, BlockDef
from zenblocks.block_graph import BlockGraph, validate_block_graph
from zenblocks.snap_engine import SnapEngine
from zenblocks.code_generator import CodeGenerator
from zenblocks.layout_engine import LayoutEngine

class TestBlockGraph(unittest.TestCase):
    def setUp(self):
        BlockRegistry.clear()
        
        # Register test blocks
        BlockRegistry.register(BlockDef(
            block_type="event_test", category="Events", shape="event", output="statement",
            has_body=True, code_template="def on_test():\n{body}"
        ))
        BlockRegistry.register(BlockDef(
            block_type="statement_test", category="Test", shape="statement", inputs=[], output="statement",
            has_body=False, code_template="print('test')"
        ))
        BlockRegistry.register(BlockDef(
            block_type="control_test", category="Control", shape="control", inputs=["boolean"], output="statement",
            has_body=True, code_template="if {0}:\n{body}"
        ))
        BlockRegistry.register(BlockDef(
            block_type="value_test", category="Math", shape="value", inputs=[], output="value",
            has_body=False, code_template="42"
        ))
        BlockRegistry.register(BlockDef(
            block_type="boolean_test", category="Logic", shape="boolean", inputs=[], output="boolean",
            has_body=False, code_template="True"
        ))

    def test_graph_validation_valid(self):
        graph = {"blocks": {}}
        b1 = Block("event_test")
        b2 = Block("statement_test")
        
        b1.next = b2.id
        b2.parent = b1.id
        
        graph["blocks"][b1.id] = b1
        graph["blocks"][b2.id] = b2
        
        self.assertTrue(validate_block_graph(graph["blocks"]))

    def test_graph_validation_cycle(self):
        graph = {"blocks": {}}
        b1 = Block("statement_test")
        b2 = Block("statement_test")
        
        b1.next = b2.id
        b2.next = b1.id # Cycle!
        
        graph["blocks"][b1.id] = b1
        graph["blocks"][b2.id] = b2
        
        with self.assertRaises(ValueError) as context:
            validate_block_graph(graph["blocks"])
        self.assertIn("Cycle detected", str(context.exception))

    def test_snap_engine_types(self):
        graph = BlockGraph()
        t_block = Block("event_test")
        t_block.position = (100, 100)
        graph.add_block(t_block)
        
        m_block = Block("statement_test")
        graph.add_block(m_block)
        
        # Calculate sizes first
        LayoutEngine.calculate_dimensions(graph)
        
        # Manually position m_block near t_block's bottom connector
        tw, th = t_block.size
        # t_block connector is at (100 + tw/2, 100 + th)
        # m_block connector is at (mx + mw/2, my)
        # We want mx + mw/2 = 100 + tw/2
        # Let's just set position directly such that connectors align
        m_block.position = (100, 100 + th - 5) # Within 20px
        
        # We must re-calculate to update connector coordinates after moving
        # This will set tw/th and the connector x to 24 relative to block
        LayoutEngine.calculate_dimensions(graph)
        
        snap = SnapEngine.find_snap(m_block.id, graph)
        self.assertIsNotNone(snap)
        self.assertEqual(snap["target"], t_block.id)
        self.assertEqual(snap["type"], "next")
        
    def test_code_generation(self):
        graph = BlockGraph()
        
        b1 = Block("event_test")
        b2 = Block("statement_test")
        
        b1.next = b2.id
        b2.parent = b1.id
        
        graph.add_block(b1)
        graph.add_block(b2)
        
        code = CodeGenerator.generate(graph)
        self.assertIn("def on_test():", code)
        self.assertIn("print('test')", code)

    def test_connector_coordinates(self):
        graph = BlockGraph()
        b = Block("statement_test")
        b.position = (100, 100)
        graph.add_block(b)
        
        LayoutEngine.calculate_dimensions(graph)
        
        # Statement should have top_statement and bottom_statement
        kinds = [c.kind for c in b.connectors]
        self.assertIn("top_statement", kinds)
        self.assertIn("bottom_statement", kinds)
        
        # Verify absolute coordinates: X=24 relative to block
        top_conn = next(c for c in b.connectors if c.kind == "top_statement")
        self.assertEqual(top_conn.x, 100 + 24)
        self.assertEqual(top_conn.y, 100)

    def test_control_block_resize(self):
        graph = BlockGraph()
        c = Block("control_test") # if... {body}
        graph.add_block(c)
        
        LayoutEngine.calculate_dimensions(graph)
        initial_h = c.size[1]
        
        # Add a child statement
        s = Block("statement_test")
        graph.add_block(s)
        c.children.append(s.id)
        s.parent = c.id
        
        LayoutEngine.calculate_dimensions(graph)
        new_h = c.size[1]
        
        # Formula: HEADER(34) + TOP_PAD(6) + max(20, child_h) + BOTTOM_PAD(6) + FOOTER(10)
        # child_h = 34. max(20, 34) = 34.
        # Height = 34 + 6 + 34 + 6 + 10 = 90
        expected_h = 90
        self.assertEqual(new_h, expected_h)
        self.assertGreater(new_h, initial_h)

    def test_multi_nesting_reflow(self):
        graph = BlockGraph()
        c = Block("control_test") # Header: 36, Footer: 10
        graph.add_block(c)
        
        s1 = Block("statement_test") # Height: 36
        graph.add_block(s1)
        c.children.append(s1.id)
        s1.parent = c.id
        
        s2 = Block("statement_test")
        graph.add_block(s2)
        s1.next = s2.id
        s2.parent = s1.id # wait, s2 parent is s1 or c? Logic says s2.parent=s1 or c?
        # In our graph, children is a list of roots of bodies.
        # s1 is a root in c.children. s2 is next to s1.
        
        LayoutEngine.calculate_dimensions(graph)
        
        # Expected height of C:
        # header(34) + TOP_PAD(6) + (s1_h + s2_h + spacing) + BOTTOM_PAD(6) + FOOTER(10)
        # 34 + 6 + (34 + 34 + 6) + 6 + 10 = 130
        self.assertEqual(c.size[1], 130)
        
        # Check positions
        # c at (0,0). 
        # s1 is at (18, 34[header] + 6[top_pad]) = (18, 40)
        # s2 at (18, 40 + 34[s1_h] + 6[spacing]) = (18, 80)
        self.assertEqual(s1.position, (18 + c.position[0], 40 + c.position[1]))
        self.assertEqual(s2.position, (18 + c.position[0], 80 + c.position[1]))
        

class TestLayout(unittest.TestCase):
    def test_control_layout(self):
        from zenblocks.block_registry import initialize_registry
        initialize_registry()
        
        graph = BlockGraph()
        if_b = Block("control_if")
        graph.add_block(if_b)
        
        if_b.position = (0, 0)
        LayoutEngine.calculate_dimensions(graph)
        
        # Header length: 8 (pad) + 16 (label "if") + 8 (gap) + 22 (bool socket) + 8 (input margin) = 62
        # Width is max(62, MIN_WIDTH=100) = 100.
        self.assertEqual(if_b.size[0], 100)
        
        # Height: 34 (Header) + 6 (PadT) + 20 (MinBody) + 6 (PadB) + 10 (Footer) = 76
        self.assertEqual(if_b.size[1], 76)
        
        # Connector at 24px
        LayoutEngine.update_connectors(if_b, graph)
        top = next(c for c in if_b.connectors if c.kind == "top_statement")
        self.assertEqual(top.x, 24)
        
        # Boolean socket position: 8 (pad) + 16 (if) + 8 (gap) = 32
        bool_input = next(c for c in if_b.connectors if c.name == "0")
        self.assertEqual(bool_input.x, 32)

if __name__ == '__main__':
    unittest.main()
