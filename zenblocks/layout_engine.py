class LayoutEngine:
    BASE_HEIGHT = 34
    MIN_WIDTH = 100
    STATEMENT_CONNECTOR_X = 24
    HEADER_HEIGHT = 34
    BODY_OFFSET_Y = 34
    CHILD_X = 18
    CHILD_SPACING = 6
    BODY_PADDING_TOP = 6
    BODY_PADDING_BOTTOM = 6
    FOOTER_HEIGHT = 10
    FONT_WIDTH_APPROX = 8
    PADDING_X = 12
    PADDING_Y = 8

    @staticmethod
    def update_connectors(block, graph):
        if not block.definition: return
        from .connectors import Connector
        block.connectors = []
        x, y = block.position
        _, h = block.size
        b_def = block.definition
        shape = b_def.shape
        cat = b_def.category.lower()
        
        # 1. Statement/Control/Event Connections
        if shape in ['statement', 'control']:
            block.connectors.append(Connector('top_statement', x + LayoutEngine.STATEMENT_CONNECTOR_X, y))
            block.connectors.append(Connector('bottom_statement', x + LayoutEngine.STATEMENT_CONNECTOR_X, y + h))
        elif shape == 'event':
            block.connectors.append(Connector('bottom_statement', x + LayoutEngine.STATEMENT_CONNECTOR_X, y + h))
        elif shape == 'value':
            block.connectors.append(Connector('value_output', x, y + LayoutEngine.HEADER_HEIGHT / 2))
        elif shape == 'boolean':
            block.connectors.append(Connector('boolean_output', x, y + LayoutEngine.HEADER_HEIGHT / 2))

        # 2. Input Sockets
        label_text = b_def.label or block.label
        label_w = len(label_text) * LayoutEngine.FONT_WIDTH_APPROX
        socket_y = y + LayoutEngine.HEADER_HEIGHT / 2
        is_math_op = cat == "math" and label_text in ["+", "-", "*", "/", "%"]

        if is_math_op and len(b_def.inputs) == 2:
            # (Input 0) LAB (Input 1)
            # Socket 0
            block.connectors.append(Connector('value_input', x + 10, socket_y, name="0"))
            w0 = 40
            if block.inputs.get("0") and graph:
                c0 = graph.get_block(block.inputs["0"])
                if c0: w0 = c0.size[0]
            # Socket 1
            lx = x + 10 + w0 + 8
            block.connectors.append(Connector('value_input', lx + label_w + 8, socket_y, name="1"))
        elif shape == "control" and len(b_def.inputs) > 0:
            # LABEL (8) SOCK
            curr_x = x + 8 + label_w + 8
            for i, inp_type in enumerate(b_def.inputs):
                key = str(i)
                kind = 'boolean_input' if inp_type == 'boolean' else 'value_input'
                block.connectors.append(Connector(kind, curr_x, socket_y, name=key))
                child_id = block.inputs.get(key)
                if child_id and graph:
                    c = graph.get_block(child_id)
                    if c: curr_x += c.size[0] + 8
                    else: curr_x += (22 if inp_type == 'boolean' else 40) + 8
                else:
                    curr_x += (22 if inp_type == 'boolean' else 40) + 8
        else:
            # 10 + LABEL + (8) + SOCK
            curr_x = x + 10 + label_w + (8 if b_def.inputs else 0)
            for i, inp_type in enumerate(b_def.inputs):
                key = str(i)
                kind = 'boolean_input' if inp_type == 'boolean' else 'value_input'
                block.connectors.append(Connector(kind, curr_x, socket_y, name=key))
                child_id = block.inputs.get(key)
                if child_id and graph:
                    c = graph.get_block(child_id)
                    if c: curr_x += c.size[0] + 8
                    else: curr_x += (22 if inp_type == 'boolean' else 40) + 8
                else:
                    curr_x += (22 if inp_type == 'boolean' else 40) + 8

        if b_def.has_body:
            # CHILD_X is 18. STATEMENT_CONNECTOR_X is 24.
            # The body slot is where the first child root attaches.
            # Its position should be (x + 24, y + 34) relative to the block.
            # Wait, the body indent is 18px. So children start at x + 18.
            # Their top connector is at child.x + 24 = parent.x + 18 + 24 = parent.x + 42.
            block.connectors.append(Connector('body_slot', x + 42, y + LayoutEngine.HEADER_HEIGHT))

    @staticmethod
    def calculate_dimensions(graph):
        """
        Calculates width and height of all blocks top-down based on the BlockGraph structure.
        """
        def calculate_size(block_id):
            block = graph.get_block(block_id)
            if not block or not block.definition:
                return 0, 0
                
            b_def = block.definition
            label_text = b_def.label or block.label
            label_width = len(label_text) * LayoutEngine.FONT_WIDTH_APPROX
            
            # 1. Calculate Base Width
            cat = b_def.category.lower()
            is_math_op = cat == "math" and label_text in ["+", "-", "*", "/", "%"]
            
            if is_math_op and len(b_def.inputs) == 2:
                # Math OP: (Input 0) LABEL (Input 1)
                w0, _ = calculate_size(block.inputs.get("0")) if block.inputs.get("0") else (40, 24)
                w1, _ = calculate_size(block.inputs.get("1")) if block.inputs.get("1") else (40, 24)
                width = 10 + w0 + 8 + label_width + 8 + w1 + 10
            elif b_def.shape == "control" and len(b_def.inputs) > 0:
                # Control: label (8px pad) + gap(8px) + socket
                width = 8 + label_width + 8
                for i, inp_type in enumerate(b_def.inputs):
                    key = str(i)
                    w, _ = calculate_size(block.inputs.get(key)) if block.inputs.get(key) else (22 if inp_type == 'boolean' else 40, 24)
                    width += w + 8
                width += 8 # trailing margin
                width = max(width, LayoutEngine.MIN_WIDTH)
            else:
                # Standard: Padding + Label + Inputs + Padding
                input_width = 0
                for i, inp_type in enumerate(b_def.inputs):
                    key = str(i)
                    w, _ = calculate_size(block.inputs.get(key)) if block.inputs.get(key) else (22 if inp_type == 'boolean' else 40, 24)
                    input_width += w + 8
                width = 10 + label_width + (input_width if input_width else 0) + 10
                width = max(width, LayoutEngine.MIN_WIDTH)

            # 2. Calculate Base Height
            height = LayoutEngine.HEADER_HEIGHT
            
            if b_def.has_body:
                child_h_sum = 0
                n = 0
                for child_id in block.children:
                    curr_id = child_id
                    while curr_id:
                        c_block = graph.get_block(curr_id)
                        if not c_block: break
                        _, ch = calculate_size(curr_id)
                        child_h_sum += ch
                        n += 1
                        curr_id = c_block.next
                
                body_content_h = child_h_sum
                if n > 0:
                    body_content_h += LayoutEngine.CHILD_SPACING * (n - 1)
                
                height = (LayoutEngine.HEADER_HEIGHT + 
                          LayoutEngine.BODY_PADDING_TOP + 
                          max(20, body_content_h) + 
                          LayoutEngine.BODY_PADDING_BOTTOM + 
                          LayoutEngine.FOOTER_HEIGHT)
                
            block.size = (width, height)
            return width, height

        roots = []
        for b_id, block in graph.blocks.items():
            if block.parent is None:
                roots.append(b_id)
                
        for root_id in roots:
            calculate_size(root_id)
            
        def propagate_pos(block_id, x, y):
            block = graph.get_block(block_id)
            if not block or not block.definition:
                return
            block.position = (x, y)
            
            b_def = block.definition
            label_text = b_def.label or block.label
            label_w = len(label_text) * LayoutEngine.FONT_WIDTH_APPROX
            cat = b_def.category.lower()
            is_math_op = cat == "math" and label_text in ["+", "-", "*", "/", "%"]
            
            if is_math_op and len(b_def.inputs) == 2:
                # Input 0: x + 10
                child0_id = block.inputs.get("0")
                w0 = 40
                if child0_id:
                    child0 = graph.get_block(child0_id)
                    propagate_pos(child0_id, x + 10, y)
                    w0 = child0.size[0]
                
                # Input 1: x + 10 + w0 + 8 + label_w + 8
                child1_id = block.inputs.get("1")
                if child1_id:
                    propagate_pos(child1_id, x + 10 + w0 + 8 + label_w + 8, y)
            elif b_def.shape == "control" and len(b_def.inputs) > 0:
                curr_x = x + 8 + label_w + 8
                for i, inp_type in enumerate(b_def.inputs):
                    key = str(i)
                    child_id = block.inputs.get(key)
                    if child_id:
                        c_block = graph.get_block(child_id)
                        propagate_pos(child_id, curr_x, y)
                        curr_x += c_block.size[0] + 8
                    else:
                        curr_x += (22 if inp_type == 'boolean' else 40) + 8
            else:
                curr_x = x + 10 + label_w + (8 if b_def.inputs else 0)
                for i, inp_type in enumerate(b_def.inputs):
                    key = str(i)
                    child_id = block.inputs.get(key)
                    if child_id:
                        c_block = graph.get_block(child_id)
                        propagate_pos(child_id, curr_x, y)
                        curr_x += c_block.size[0] + 8
                    else:
                        curr_x += (22 if inp_type == 'boolean' else 40) + 8

            if b_def.has_body:
                cx = x + LayoutEngine.CHILD_X
                cy = y + LayoutEngine.HEADER_HEIGHT + LayoutEngine.BODY_PADDING_TOP
                for child_id in block.children:
                    curr_id = child_id
                    while curr_id:
                        c_block = graph.get_block(curr_id)
                        if c_block:
                            propagate_pos(curr_id, cx, cy)
                            cy += c_block.size[1] + LayoutEngine.CHILD_SPACING
                            curr_id = c_block.next
                        else:
                            break
                            
            if block.next:
                nx = x
                ny = y + block.size[1]
                propagate_pos(block.next, nx, ny)

            LayoutEngine.update_connectors(block, graph)

        for root_id in roots:
            b = graph.get_block(root_id)
            if b:
                propagate_pos(root_id, b.position[0], b.position[1])
