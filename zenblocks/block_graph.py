from typing import Dict
from .block_types import Block
from .block_registry import BlockRegistry

def validate_block_graph(blocks: Dict[str, Block]) -> bool:
    """
    Validates the entire block graph against strict invariant rules.
    Returns True if valid, raises ValueError if invalid.
    """
    visited = set()
    
    for b_id, block in blocks.items():
        if b_id != block.id:
            raise ValueError(f"ID mismatch: key {b_id} != block.id {block.id}")
            
        b_def = block.definition
        if not b_def:
            raise ValueError(f"Block {block.id} has unknown type {block.type}")
            
        shape = b_def.shape
        
        # 4. Event blocks cannot have parents
        if shape == "event" and block.parent:
            raise ValueError(f"EventBlock {block.id} cannot have a parent.")
            
        # 5. Value/Boolean blocks cannot have next or children connections
        if shape in ["value", "boolean"]:
            if block.next or block.children:
                raise ValueError(f"{shape.capitalize()} block {block.id} cannot have 'next' or 'children'.")
                
        # 6. Boolean blocks may only connect to boolean input sockets.
        # This is checked from the parent's perspective below.
        
        # Check inputs
        for input_name, target_id in block.inputs.items():
            if target_id not in blocks:
                raise ValueError(f"Block {block.id} references missing input {target_id}")
            target_block = blocks[target_id]
            target_def = target_block.definition
            if not target_def:
                continue
                
            allowed_inputs = b_def.allowed_inputs
            # We assume inputs in registry are ordered, or we map by index.
            # Simplified: just ensure boolean blocks go to boolean inputs, value to value.
            if target_def.shape == "boolean" and "boolean" not in allowed_inputs:
                raise ValueError(f"Boolean block {target_id} connected to non-boolean socket on {block.id}")

        # 7. Control blocks may only contain statement blocks 
        # (Control blocks can contain control blocks, which are 'control' shape. 'statement' and 'control' are statements)
        if block.children:
            if not b_def.has_body:
                raise ValueError(f"Block {block.id} has children but definition denies body.")
            for child_id in block.children:
                if child_id not in blocks:
                    raise ValueError(f"Block {block.id} references missing child {child_id}")
                c_def = blocks[child_id].definition
                if c_def and c_def.shape not in ["statement", "control"]:
                    raise ValueError(f"Control body contains non-statement block {child_id}")

        # 3. Statement chains must not contain cycles (DFS)
        if b_id not in visited:
            path = set()
            curr = b_id
            while curr:
                if curr in path:
                    raise ValueError(f"Cycle detected in statement chain at block {curr}")
                path.add(curr)
                visited.add(curr)
                curr = blocks[curr].next if curr in blocks else None

    return True

class BlockGraph:
    def __init__(self):
        self.blocks: Dict[str, Block] = {}
        self.variables: Dict[str, Dict] = {}

    def add_block(self, block: Block):
        """Adds a block without validation (use Workspace to validate)."""
        self.blocks[block.id] = block

    def remove_block(self, block_id: str):
        """Recursively removes a block and unlinks it from the graph."""
        if block_id not in self.blocks:
            return
            
        block = self.blocks[block_id]
        
        if block.parent and block.parent in self.blocks:
            parent_block = self.blocks[block.parent]
            if parent_block.next == block_id:
                parent_block.next = None
            if block_id in parent_block.children:
                parent_block.children.remove(block_id)
            for key, val in list(parent_block.inputs.items()):
                if val == block_id:
                    del parent_block.inputs[key]
        
        if block.next:
            self.remove_block(block.next)
        for child_id in list(block.children):
            self.remove_block(child_id)
        for input_id in list(block.inputs.values()):
            self.remove_block(input_id)

        del self.blocks[block_id]

    def get_block(self, block_id: str) -> Block:
        return self.blocks.get(block_id)

