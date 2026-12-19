from dataclasses import dataclass, field
from typing import List, Dict, Optional

@dataclass
class BlockDef:
    block_type: str
    category: str
    shape: str            # 'event', 'statement', 'value', 'boolean', 'control'
    inputs: List[str] = field(default_factory=list)
    output: str = "none"
    has_body: bool = False
    label: str = ""
    code_template: str = ""

class BlockRegistry:
    _blocks: Dict[str, BlockDef] = {}

    @classmethod
    def register(cls, definition: BlockDef):
        """Registers a new block type into the system."""
        cls._blocks[definition.block_type] = definition

    @classmethod
    def get(cls, block_type: str) -> Optional[BlockDef]:
        """Retrieves a block definition by type."""
        return cls._blocks.get(block_type)
        
    @classmethod
    def get_all(cls) -> Dict[str, BlockDef]:
        """Returns all registered blocks."""
        return cls._blocks

    @classmethod
    def clear(cls):
        """Clears the registry (useful for testing)."""
        cls._blocks.clear()

# --- Modular Registration Functions ---

def register_control_blocks():
    BlockRegistry.register(BlockDef(
        block_type="control_if", category="Control", shape="control", label="if",
        inputs=["boolean"], output="statement", has_body=True,
        code_template="if {0}:\n{body}"
    ))
    BlockRegistry.register(BlockDef(
        block_type="control_if_else", category="Control", shape="control", label="if/else",
        inputs=["boolean"], output="statement", has_body=True,
        code_template="if {0}:\n{body}\nelse:\n{body_else}"
    ))
    BlockRegistry.register(BlockDef(
        block_type="control_repeat", category="Control", shape="control", label="repeat",
        inputs=["value"], output="statement", has_body=True,
        code_template="for _ in range(int({0})):\n{body}"
    ))
    BlockRegistry.register(BlockDef(
        block_type="control_while", category="Control", shape="control", label="while",
        inputs=["boolean"], output="statement", has_body=True,
        code_template="while {0}:\n{body}"
    ))
    BlockRegistry.register(BlockDef(
        block_type="control_wait", category="Control", shape="statement", label="wait",
        inputs=["value"], output="statement", has_body=False,
        code_template="time.sleep({0})"
    ))

def register_logic_blocks():
    BlockRegistry.register(BlockDef(block_type="logic_true", category="Logic", shape="boolean", label="true", output="boolean", code_template="True"))
    BlockRegistry.register(BlockDef(block_type="logic_false", category="Logic", shape="boolean", label="false", output="boolean", code_template="False"))
    BlockRegistry.register(BlockDef(block_type="logic_equals", category="Logic", shape="boolean", label="=", inputs=["value", "value"], output="boolean", code_template="({0} == {1})"))
    BlockRegistry.register(BlockDef(block_type="logic_not_equals", category="Logic", shape="boolean", label="!=", inputs=["value", "value"], output="boolean", code_template="({0} != {1})"))
    BlockRegistry.register(BlockDef(block_type="logic_greater", category="Logic", shape="boolean", label=">", inputs=["value", "value"], output="boolean", code_template="({0} > {1})"))
    BlockRegistry.register(BlockDef(block_type="logic_less", category="Logic", shape="boolean", label="<", inputs=["value", "value"], output="boolean", code_template="({0} < {1})"))
    BlockRegistry.register(BlockDef(block_type="logic_and", category="Logic", shape="boolean", label="and", inputs=["boolean", "boolean"], output="boolean", code_template="({0} and {1})"))
    BlockRegistry.register(BlockDef(block_type="logic_or", category="Logic", shape="boolean", label="or", inputs=["boolean", "boolean"], output="boolean", code_template="({0} or {1})"))
    BlockRegistry.register(BlockDef(block_type="logic_not", category="Logic", shape="boolean", label="not", inputs=["boolean"], output="boolean", code_template="(not {0})"))

def register_math_blocks():
    BlockRegistry.register(BlockDef(block_type="math_number", category="Math", shape="value", label="0", output="value", code_template="{0}"))
    BlockRegistry.register(BlockDef(block_type="math_add", category="Math", shape="value", label="+", inputs=["value", "value"], output="value", code_template="({0} + {1})"))
    BlockRegistry.register(BlockDef(block_type="math_sub", category="Math", shape="value", label="-", inputs=["value", "value"], output="value", code_template="({0} - {1})"))
    BlockRegistry.register(BlockDef(block_type="math_mul", category="Math", shape="value", label="*", inputs=["value", "value"], output="value", code_template="({0} * {1})"))
    BlockRegistry.register(BlockDef(block_type="math_div", category="Math", shape="value", label="/", inputs=["value", "value"], output="value", code_template="({0} / {1})"))
    BlockRegistry.register(BlockDef(block_type="math_modulo", category="Math", shape="value", label="%", inputs=["value", "value"], output="value", code_template="({0} % {1})"))
    BlockRegistry.register(BlockDef(block_type="math_random", category="Math", shape="value", label="random", inputs=["value", "value"], output="value", code_template="random.randint(int({0}), int({1}))"))
    BlockRegistry.register(BlockDef(block_type="math_round", category="Math", shape="value", label="round", inputs=["value"], output="value", code_template="round({0})"))
    BlockRegistry.register(BlockDef(block_type="math_abs", category="Math", shape="value", label="abs", inputs=["value"], output="value", code_template="abs({0})"))

def register_variable_blocks():
    BlockRegistry.register(BlockDef(block_type="var_init", category="Variables", shape="statement", label="initialize", inputs=["value", "value"], output="statement", code_template="{0} = {1}"))
    BlockRegistry.register(BlockDef(block_type="var_set", category="Variables", shape="statement", label="set", inputs=["value", "value"], output="statement", code_template="{0} = {1}"))
    BlockRegistry.register(BlockDef(block_type="var_get", category="Variables", shape="value", label="get", inputs=["value"], output="value", code_template="{0}"))
    BlockRegistry.register(BlockDef(block_type="var_change", category="Variables", shape="statement", label="change by", inputs=["value", "value"], output="statement", code_template="{0} = {0} + {1}"))

def register_graphics_blocks():
    BlockRegistry.register(BlockDef(block_type="gfx_fill_rect", category="Graphics", shape="statement", label="fill rect", inputs=["value", "value", "value", "value", "value"], output="statement", code_template="gfx.fill_rect({0}, {1}, {2}, {3}, {4})"))
    BlockRegistry.register(BlockDef(block_type="gfx_draw_rect", category="Graphics", shape="statement", label="draw rect", inputs=["value", "value", "value", "value", "value"], output="statement", code_template="gfx.draw_rect({0}, {1}, {2}, {3}, {4})"))
    BlockRegistry.register(BlockDef(block_type="gfx_draw_rounded_rect", category="Graphics", shape="statement", label="round rect", inputs=["value", "value", "value", "value", "value", "value"], output="statement", code_template="gfx.draw_rounded_rect({0}, {1}, {2}, {3}, {4}, {5})"))
    BlockRegistry.register(BlockDef(block_type="gfx_draw_circle", category="Graphics", shape="statement", label="draw circle", inputs=["value", "value", "value", "value"], output="statement", code_template="gfx.draw_circle({0}, {1}, {2}, {3})"))
    BlockRegistry.register(BlockDef(block_type="gfx_fill_circle", category="Graphics", shape="statement", label="fill circle", inputs=["value", "value", "value", "value"], output="statement", code_template="gfx.fill_circle({0}, {1}, {2}, {3})"))
    BlockRegistry.register(BlockDef(block_type="gfx_draw_line", category="Graphics", shape="statement", label="draw line", inputs=["value", "value", "value", "value", "value"], output="statement", code_template="gfx.draw_line({0}, {1}, {2}, {3}, {4})"))
    BlockRegistry.register(BlockDef(block_type="gfx_draw_text", category="Graphics", shape="statement", label="draw text", inputs=["value", "value", "value", "value"], output="statement", code_template="gfx.draw_text({0}, {1}, {2}, {3})"))
    BlockRegistry.register(BlockDef(block_type="gfx_clear", category="Graphics", shape="statement", label="clear", output="statement", code_template="gfx.clear()"))
    BlockRegistry.register(BlockDef(block_type="gfx_show_toast", category="Graphics", shape="statement", label="show toast", inputs=["value"], output="statement", code_template="gfx.show_toast({0})"))
    BlockRegistry.register(BlockDef(block_type="gfx_alert", category="Graphics", shape="statement", label="alert", inputs=["value", "value"], output="statement", code_template="gfx.alert({0}, {1})"))
    BlockRegistry.register(BlockDef(block_type="gfx_set_mode", category="Graphics", shape="statement", label="set mode", inputs=["value"], output="statement", code_template="gfx.set_mode({0})"))
    BlockRegistry.register(BlockDef(block_type="gfx_switch_screen", category="Graphics", shape="statement", label="switch screen", inputs=["value"], output="statement", code_template="switch_screen({0})"))

def register_services_blocks():
    BlockRegistry.register(BlockDef(block_type="svc_delay", category="Services", shape="statement", label="delay", inputs=["value"], output="statement", code_template="services.delay({0})"))
    BlockRegistry.register(BlockDef(block_type="svc_play_sound", category="Services", shape="statement", label="play sound", inputs=["value"], output="statement", code_template="services.play_sound({0})"))
    BlockRegistry.register(BlockDef(block_type="svc_read_sensor", category="Services", shape="value", label="read sensor", inputs=["value"], output="value", code_template="services.read_sensor({0})"))
    BlockRegistry.register(BlockDef(block_type="svc_network_send", category="Services", shape="statement", label="network send", inputs=["value"], output="statement", code_template="services.network_send({0})"))
    BlockRegistry.register(BlockDef(block_type="svc_vibrate", category="Services", shape="statement", label="vibrate", inputs=["value"], output="statement", code_template="services.vibrate({0})"))
    BlockRegistry.register(BlockDef(block_type="svc_log", category="Services", shape="statement", label="log", inputs=["value"], output="statement", code_template="print({0})"))

def initialize_registry():
    BlockRegistry.clear()
    register_control_blocks()
    register_logic_blocks()
    register_math_blocks()
    register_variable_blocks()
    register_graphics_blocks()
    register_services_blocks()

# Perform initial registration
initialize_registry()
