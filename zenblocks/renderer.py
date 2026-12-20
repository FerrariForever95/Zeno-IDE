import tkinter as tk
from .block_types import Block

class BlockRenderer:
    """Renderer draws blocks on the canvas without executing or holding program logic."""
    def __init__(self, canvas: tk.Canvas):
        self.canvas = canvas
        self.item_ids = {} # block_id -> list of canvas item IDs
        self.canvas_to_block = {} # canvas_item -> block_id
        self.scale = 1.0
        self.selected_id = None
        
    def draw_graph(self, graph):
        self.canvas.delete("all")
        self.item_ids.clear()
        self.canvas_to_block.clear()
        
        # Draw in hierarchical order: Parents then children
        roots = [b for b_id, b in graph.blocks.items() if b.parent is None]
        
        def draw_recursive(block_id):
            b = graph.get_block(block_id)
            if not b: return
            self._draw_block(b, graph)
            # Draw connected next blocks
            if b.next:
                draw_recursive(b.next)
            # Draw children (nested)
            for child_id in b.children:
                draw_recursive(child_id)
            # Draw inputs (if any are blocks)
            for kin, bid in b.inputs.items():
                draw_recursive(bid)

        for root in roots:
            draw_recursive(root.id)
            
    def _draw_block(self, block: Block, graph=None):
        if not block.definition: return
        b_def = block.definition
        x, y = block.position
        w, h = block.size
        s = self.scale
        
        # Apply scaling
        x, y, w, h = x*s, y*s, w*s, h*s
        
        cat = b_def.category.lower()
        colors = {
            "control": "#FF9800", "logic": "#4CAF50", "math": "#2196F3",
            "variables": "#FF5722", "graphics": "#9C27B0", "services": "#00BCD4",
            "events": "#FFC107", "ui components": "#E91E63"
        }
        color = colors.get(cat, "#888888")
        outline = "#FFD54F" if block.id == self.selected_id else "#333333"
        outline_w = 3 if block.id == self.selected_id else 2
        items = []
        shape = b_def.shape

        # STEP 1: Block Body
        if shape == "value":
            # Capsule
            r = h / 2
            items.append(self.canvas.create_oval(x, y, x+h, y+h, fill=color, outline=color))
            items.append(self.canvas.create_oval(x+w-h, y, x+w, y+h, fill=color, outline=color))
            items.append(self.canvas.create_rectangle(x+r, y, x+w-r, y+h, fill=color, outline=color, width=0))
            items.append(self.canvas.create_line(x+r, y, x+w-r, y, fill=outline, width=outline_w))
            items.append(self.canvas.create_line(x+r, y+h, x+w-r, y+h, fill=outline, width=outline_w))
        elif shape == "boolean":
            # Hexagon
            pts = [x+8*s, y, x+w-8*s, y, x+w, y+h/2, x+w-8*s, y+h, x+8*s, y+h, x, y+h/2]
            items.append(self.canvas.create_polygon(*pts, fill=color, outline=outline, width=outline_w))
        elif shape == "control":
            hh = 34 * s
            fh = 10 * s
            ind = 18 * s
            pts = [x, y, x+w, y, x+w, y+hh, x+ind, y+hh, x+ind, y+h-fh, x+w, y+h-fh, x+w, y+h, x, y+h]
            items.append(self.canvas.create_polygon(*pts, fill=color, outline=outline, width=outline_w))
        elif shape == "event":
            # Rounded top hat
            pts = [x, y+10*s, x+10*s, y, x+w, y, x+w, y+h, x, y+h]
            items.append(self.canvas.create_polygon(*pts, fill=color, outline=outline, width=outline_w))
        else: # statement
            items.append(self.canvas.create_rectangle(x, y, x+w, y+h, fill=color, outline=outline, width=outline_w))

        # STEP 2: Connector Tabs (Puzzle / Value Tabs)
        def get_slot(tx, ty):
            return [tx-9*s, ty, tx-5*s, ty+4*s, tx-4*s, ty+8*s, tx+4*s, ty+8*s, tx+5*s, ty+4*s, tx+9*s, ty]
        def get_tab(tx, ty):
            return [tx+9*s, ty, tx+5*s, ty+4*s, tx+4*s, ty+8*s, tx-4*s, ty+8*s, tx-5*s, ty+4*s, tx-9*s, ty]

        tab_x = x + 24 * s
        if shape in ["statement", "control"]:
            # Top Slot
            pts = get_slot(tab_x, y)
            items.append(self.canvas.create_polygon(*pts, fill="#1a1a1a", outline="#333", width=2))
            # Bottom Tab
            pts = get_tab(tab_x, y + h)
            items.append(self.canvas.create_polygon(*pts, fill=color, outline="#333", width=2))
        elif shape == "event":
            pts = get_tab(tab_x, y + h)
            items.append(self.canvas.create_polygon(*pts, fill=color, outline="#333", width=2))
        elif shape == "value":
            # Right tab
            pts = [x+w, y+h/4, x+w+6*s, y+h/2, x+w, y+3*h/4]
            items.append(self.canvas.create_polygon(*pts, fill=color, outline="#333", width=2))
        elif shape == "boolean":
            # Right point tab
            pts = [x+w, y+h/4, x+w+6*s, y+h/2, x+w, y+3*h/4]
            items.append(self.canvas.create_polygon(*pts, fill=color, outline="#333", width=2))

        if shape == "control":
            # Inner body slot tab
            pts = get_tab(x + 42 * s, y + 34 * s)
            items.append(self.canvas.create_polygon(*pts, fill=color, outline="#333", width=2))

        # STEP 3: Sockets
        for conn in block.connectors:
            cx, cy = conn.x * s, conn.y * s
            sw, sh = 40 * s, 24 * s
            if graph and conn.name in block.inputs:
                child = graph.get_block(block.inputs[conn.name])
                if child: sw, sh = child.size[0]*s, child.size[1]*s
            
            if conn.kind == "value_input":
                # Circle or Capsule hole
                if graph and conn.name in block.inputs:
                    child = graph.get_block(block.inputs[conn.name])
                    if child and child.definition.shape == "value":
                        cr = sh/2
                        items.append(self.canvas.create_oval(cx, cy-sh/2, cx+sh, cy+sh/2, fill="#1a1a1a", outline="#444"))
                        items.append(self.canvas.create_oval(cx+sw-sh, cy-sh/2, cx+sw, cy+sh/2, fill="#1a1a1a", outline="#444"))
                        items.append(self.canvas.create_rectangle(cx+cr, cy-sh/2, cx+sw-cr, cy+sh/2, fill="#1a1a1a", outline="#444", width=0))
                        continue
                rad = 11 * s
                items.append(self.canvas.create_oval(cx-rad, cy-9*s, cx+rad, cy+9*s, fill="#ffffff", outline="#444"))
                if not (graph and conn.name in block.inputs):
                    val_txt = str(block.values.get(conn.name, "0"))[:6]
                    items.append(self.canvas.create_text(cx, cy, text=val_txt, fill="#111111", font=("Segoe UI", max(7, int(8 * s))), anchor="center"))
            elif conn.kind == "boolean_input":
                # Hex hole
                bw, bh = max(22*s, sw), max(16*s, sh)
                pts = [cx+8*s, cy-bh/2, cx+bw-8*s, cy-bh/2, cx+bw, cy, cx+bw-8*s, cy+bh/2, cx+8*s, cy+bh/2, cx, cy]
                items.append(self.canvas.create_polygon(*pts, fill="#1a1a1a", outline="#444"))
                if not (graph and conn.name in block.inputs):
                    val_txt = str(block.values.get(conn.name, "T"))[:4]
                    items.append(self.canvas.create_text(cx + bw/2, cy, text=val_txt, fill="#bbbbbb", font=("Segoe UI", max(7, int(7 * s))), anchor="center"))

        # STEP 4: Labels
        label_text = str(block.values.get("0", b_def.label or block.label)) if block.type == "math_number" else (b_def.label or block.label)
        font = ("Segoe UI", int(9 * s), "bold")
        
        is_math_op = cat == "math" and label_text in ["+", "-", "*", "/", "%"]
        if is_math_op and len(block.connectors) >= 2:
            w0 = 40
            if block.inputs.get("0") and graph:
                c0 = graph.get_block(block.inputs["0"])
                if c0: w0 = c0.size[0]
            lx = x + (10 + w0 + 8) * s
            items.append(self.canvas.create_text(lx, y + 17*s, text=label_text, fill="white", font=font, anchor="w"))
        elif shape == "control":
            items.append(self.canvas.create_text(x + 8*s, y + 17*s, text=label_text, fill="white", font=font, anchor="w"))
        else:
            items.append(self.canvas.create_text(x + 10*s, y + 17*s, text=label_text, fill="white", font=font, anchor="w"))

        self.item_ids[block.id] = items
        for i in items: self.canvas_to_block[i] = block.id

    def get_block_from_item(self, item_id):
        return self.canvas_to_block.get(item_id)
