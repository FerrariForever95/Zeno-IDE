import json
from typing import Dict, Any
from .block_graph import BlockGraph
from .block_types import Block
from .block_registry import BlockRegistry

class BlockSerializer:
    """Handles serialization and deserialization of the BlockGraph to/from standard JSON."""
    
    @staticmethod
    def to_json(graph: BlockGraph) -> str:
        data = {
            "variables": graph.variables,
            "blocks": {}
        }
        
        for b_id, block in graph.blocks.items():
            data["blocks"][b_id] = {
                "id": block.id,
                "type": block.type,
                "label": block.label,
                "position": block.position,
                "size": block.size,
                "parent": block.parent,
                "next": block.next,
                "inputs": block.inputs,
                "children": block.children,
                "mutations": block.mutations,
            }
            
        return json.dumps(data, indent=2)
        
    @staticmethod
    def from_json(json_str: str) -> BlockGraph:
        graph = BlockGraph()
        if not json_str.strip():
            return graph
            
        data = json.loads(json_str)
        graph.variables = data.get("variables", {})
        
        blocks_data = data.get("blocks", {})
        
        # Instantiate blocks
        for b_id, b_data in blocks_data.items():
            b_type = b_data.get("type")
            # Create generic block
            block = Block(b_type)
            block.id = b_data.get("id", b_id)
            block.label = b_data.get("label", "")
            block.position = tuple(b_data.get("position", (0, 0)))
            block.size = tuple(b_data.get("size", (0, 0)))
            block.parent = b_data.get("parent")
            block.next = b_data.get("next")
            block.inputs = b_data.get("inputs", {})
            block.children = b_data.get("children", [])
            block.mutations = b_data.get("mutations", {})
            
            graph.blocks[block.id] = block
            
        return graph
