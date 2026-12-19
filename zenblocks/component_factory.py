from .block_types import Block
from .block_registry import BlockRegistry, BlockDef

class ComponentBlockFactory:
    """Generates dynamic block instances and templates based on Zeno UI components."""

    @staticmethod
    def _ensure_registered(b_type: str, category: str, shape: str, inputs: list, outputs: str, template: str, has_body: bool = False, label: str = ""):
        if not BlockRegistry.get(b_type):
            BlockRegistry.register(BlockDef(
                block_type=b_type, category=category, shape=shape,
                inputs=inputs, output=outputs,
                has_body=has_body, label=label or b_type, code_template=template
            ))

    @staticmethod
    def create_event_block(widget_name: str) -> Block:
        b_type = f"ui_{widget_name.lower()}_click"
        label = f"when {widget_name}.Click"
        ComponentBlockFactory._ensure_registered(
            b_type, "UI Components", "event", [], "statement",
            f"def {widget_name}_Click():\n{{body}}",
            label=label,
        )
        return Block(b_type, label=label)

    @staticmethod
    def create_set_property_block(widget_name: str, property_name: str) -> Block:
        b_type = f"ui_{widget_name.lower()}_set_{property_name.lower()}"
        label = f"Set {widget_name}.{property_name}"
        method = "set_text" if property_name.lower() == "text" else "set_value"
        ComponentBlockFactory._ensure_registered(
            b_type, "UI Components", "statement", ["value"], "statement",
            f"{widget_name}.{method}({{0}})",
            label=label,
        )
        return Block(b_type, label=label)

    @staticmethod
    def create_get_property_block(widget_name: str, property_name: str) -> Block:
        b_type = f"ui_{widget_name.lower()}_{property_name.lower()}"
        label = f"{widget_name}.{property_name}"
        attr = "text" if property_name.lower() == "text" else "value"
        ComponentBlockFactory._ensure_registered(
            b_type, "UI Components", "value", [], "value",
            f"{widget_name}.{attr}",
            label=label,
        )
        return Block(b_type, label=label)

    @staticmethod
    def register_all_widgets(widgets):
        """Pre-registers all dynamic UI component blocks based on current Designer widgets."""
        for w in widgets:
            w_name = getattr(w, "name", None) or getattr(w, "label", "Widget").replace(" ", "_")
            if w.type in ["Button", "Checkbox", "Slider", "Toggle", "List", "Dropdown", "Tabs", "Keyboard"]:
                ComponentBlockFactory.create_event_block(w_name)

            if w.type in ["Button", "Label"]:
                ComponentBlockFactory.create_set_property_block(w_name, "text")
                ComponentBlockFactory.create_get_property_block(w_name, "text")
            if w.type in ["Toggle", "Checkbox", "Slider", "ProgressBar"]:
                ComponentBlockFactory.create_set_property_block(w_name, "value")
                ComponentBlockFactory.create_get_property_block(w_name, "value")
            if w.type == "Chart":
                b_type = f"ui_{w_name.lower()}_push"
                label = f"{w_name}.push"
                ComponentBlockFactory._ensure_registered(
                    b_type, "UI Components", "statement", ["value"], "statement",
                    f"{w_name}.push({{0}})",
                    label=label,
                )
