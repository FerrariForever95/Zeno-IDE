import uuid
from typing import List, Dict, Optional, Tuple
from .block_registry import BlockRegistry, BlockDef
from .connectors import Connector

def generate_block_id() -> str:
    return f"blk_{str(uuid.uuid4().hex)[:8]}"

class Block:
    def __init__(self, block_type: str, label: str = ""):
        self.id: str = generate_block_id()
        self.type: str = block_type
        self.label: str = label or block_type
        self.parent: Optional[str] = None
        self.next: Optional[str] = None
        self.children: List[str] = []
        self.inputs: Dict[str, str] = {}
        self.values: Dict[str, str] = {}
        self.position: Tuple[int, int] = (0, 0)
        self.size: Tuple[int, int] = (120, 36)
        self.connectors: List[Connector] = []
        
    @property
    def definition(self) -> Optional[BlockDef]:
        return BlockRegistry.get(self.type)
        
    @property
    def block_type(self) -> str:
        return self.type
        
    @block_type.setter
    def block_type(self, value: str):
        self.type = value
        
    def __repr__(self):
        return f"<{self.__class__.__name__} id={self.id} type={self.type} pos={self.position}>"

class EventBlock(Block):
    pass

class StatementBlock(Block):
    pass

class ValueBlock(Block):
    pass

class BooleanBlock(Block):
    pass

class ControlBlock(Block):
    pass
