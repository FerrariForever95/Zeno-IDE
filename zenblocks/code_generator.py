import ast
from typing import List
from .block_types import Block
from .block_registry import BlockRegistry, BlockDef

class CodeGenerator:
    """Compiles the BlockGraph into a Python AST structure and outputs safe Python code."""
    
    @staticmethod
    def generate(graph) -> str:
        """Generates python code string from the BlockGraph using python ast module."""
        module_body = []
        
        needs_graphics = False
        needs_services = False
        needs_random = False
        needs_time = False

        for b_id, block in graph.blocks.items():
            b_def = block.definition
            if b_def:
                if b_def.category == "Graphics":
                    needs_graphics = True
                if b_def.category == "Services":
                    needs_services = True
                if b_def.block_type == "math_random":
                    needs_random = True
                if b_def.block_type == "control_wait":
                    needs_time = True
                    
        if needs_graphics:
            module_body.append(
                ast.Import(names=[ast.alias(name='Graphics', asname='gfx')])
            )
        if needs_services:
            module_body.append(ast.Import(names=[ast.alias(name='services')]))
        if needs_random:
            module_body.append(ast.Import(names=[ast.alias(name='random')]))
        if needs_time:
            module_body.append(ast.Import(names=[ast.alias(name='time')]))
        
        # 1. Variables
        if graph.variables:
            for name, meta in graph.variables.items():
                default_val = ast.Constant(value=0) if meta["type"] == "int" else ast.Constant(value="")
                assign = ast.Assign(targets=[ast.Name(id=name, ctx=ast.Store())], value=default_val, lineno=0)
                module_body.append(assign)
                
        # 2. Extract Event Functions
        for b_id, block in graph.blocks.items():
            b_def = block.definition
            if b_def and b_def.shape == "event":
                func_ast = CodeGenerator._generate_block_ast(block, graph)
                if func_ast:
                    module_body.extend(func_ast)

        # 3. Top-level standalone statement / control chains
        for b_id, block in graph.blocks.items():
            b_def = block.definition
            if b_def and block.parent is None and b_def.shape in ("statement", "control"):
                chain_ast = CodeGenerator._generate_chain_ast(b_id, graph)
                if chain_ast:
                    module_body.extend(chain_ast)

        module = ast.Module(body=module_body, type_ignores=[])
        ast.fix_missing_locations(module)
        return ast.unparse(module)

    @staticmethod
    def _generate_block_ast(block: Block, graph) -> List[ast.stmt]:
        b_def = block.definition
        if not b_def:
            return []

        # Resolve inputs by slot index ("0", "1", ...)
        input_values = []
        for i, inp_kind in enumerate(b_def.inputs):
            key = str(i)
            target_id = block.inputs.get(key)
            if target_id:
                val = CodeGenerator._resolve_value_ast(target_id, graph)
            else:
                default_lit = "True" if inp_kind == "boolean" else "0"
                val = block.values.get(key, default_lit)
            input_values.append(val)

        template = b_def.code_template
        if not template:
            return []
            
        # Format code template with simple string replace to valid Python
        # e.g. "print({0})"
        # If has_body, template usually contains \n{body} which we mock as "pass"
        is_body = b_def.has_body or b_def.shape == "event"
        
        formatted_code = template
        for i, val in enumerate(input_values):
            formatted_code = formatted_code.replace(f"{{{i}}}", str(val))
            
        if is_body:
            formatted_code = formatted_code.replace("{body}", "    pass")
            formatted_code = formatted_code.replace("{body_else}", "    pass")

        try:
            parsed = ast.parse(formatted_code)
        except SyntaxError as e:
            print(f"CodeGenerator SyntaxError in block {block.type}: {e} for code: {repr(formatted_code)}")
            return []

        # Find the placeholder 'pass' and replace it with children chain AST
        if is_body:
            body_statements = []
            
            if b_def.shape == "event" and block.next:
                body_statements = CodeGenerator._generate_chain_ast(block.next, graph)
            elif block.children:
                # Note: control blocks store nested children in block.children[0]
                body_statements = CodeGenerator._generate_chain_ast(block.children[0], graph)
                
            if isinstance(parsed.body[0], (ast.FunctionDef, ast.If, ast.While, ast.For)):
                if body_statements:
                    parsed.body[0].body = body_statements
                # Add globas if FunctionDef
                if isinstance(parsed.body[0], ast.FunctionDef) and graph.variables:
                    global_stmt = ast.Global(names=list(graph.variables.keys()))
                    parsed.body[0].body.insert(0, global_stmt)
                    
        return parsed.body

    @staticmethod
    def _generate_chain_ast(start_id, graph) -> List[ast.stmt]:
        statements = []
        curr_id = start_id
        while curr_id:
            block = graph.get_block(curr_id)
            if not block:
                break
                
            stmts = CodeGenerator._generate_block_ast(block, graph)
            if stmts:
                statements.extend(stmts)
                
            curr_id = block.next
            
        return statements

    @staticmethod
    def _resolve_value_ast(block_id: str, graph) -> str:
        """Returns string representations of expressions, which format into template parsed by ast."""
        block = graph.get_block(block_id)
        if not block:
            return "None"
            
        b_def = block.definition
        if not b_def:
            return "None"
            
        # Simplistic AST expression resolution via formatting template
        if b_def.shape in ["value", "boolean"]:
            if block.type == "math_number":
                return str(block.values.get("0", block.label or "0"))
            template = b_def.code_template
            if not template:
                # Literal fallback
                if block.type.startswith("logic_true"): return "True"
                if block.type.startswith("logic_false"): return "False"
                val = block.values.get("0", block.label)
                if not val.isnumeric() and val not in ["True", "False"]:
                    val = f'"{val}"'
                return val

            inputs = []
            for i, inp_kind in enumerate(b_def.inputs):
                key = str(i)
                t_id = block.inputs.get(key)
                if t_id:
                    inputs.append(CodeGenerator._resolve_value_ast(t_id, graph))
                else:
                    default_lit = "True" if inp_kind == "boolean" else "0"
                    inputs.append(str(block.values.get(key, default_lit)))

            formatted = template
            for i, val in enumerate(inputs):
                formatted = formatted.replace(f"{{{i}}}", str(val))
            return formatted
            
        return "None"

