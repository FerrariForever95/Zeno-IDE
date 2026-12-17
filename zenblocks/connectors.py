from dataclasses import dataclass

@dataclass
class Connector:
    """Represents a geometric connection point on a block."""
    kind: str  # 'top_statement', 'bottom_statement', 'value_input', 'value_output', 'boolean_input', 'boolean_output', 'body_slot'
    x: float = 0.0
    y: float = 0.0
    name: str = ""
