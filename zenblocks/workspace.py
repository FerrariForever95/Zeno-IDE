import tkinter as tk
from tkinter import simpledialog
import copy
from .block_graph import BlockGraph, validate_block_graph
from .block_types import Block
from .snap_engine import SnapEngine
from .layout_engine import LayoutEngine
from .renderer import BlockRenderer

class WorkspaceController:
    """Manages canvas events, drag and drop, and orchestrates engines."""
    def __init__(self, parent_frame, on_graph_changed=None):
        self.frame = parent_frame
        self.on_graph_changed = on_graph_changed
        
        self.canvas = tk.Canvas(self.frame, bg="#1a1a1a", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        
        self.graph = BlockGraph()
        self.renderer = BlockRenderer(self.canvas)
        
        self.dragging_id = None
        self.selected_id = None
        self.drag_start_x = 0
        self.drag_start_y = 0
        
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<Double-Button-1>", self.on_double_click)
        self.canvas.bind("<Button-3>", self.on_right_click)
        self.canvas.bind("<Delete>", lambda _e: self.delete_selected())
        self.canvas.bind("<BackSpace>", lambda _e: self.delete_selected())
        
    def add_block(self, block, x=100, y=100, auto_snap=False):
        block.position = (x, y)
        backup = copy.deepcopy(self.graph.blocks)
        self.graph.add_block(block)
        if auto_snap:
            LayoutEngine.calculate_dimensions(self.graph)
            snap = SnapEngine.find_snap(block.id, self.graph)
            if snap:
                SnapEngine.attach_blocks(block.id, snap, self.graph)
        try:
            validate_block_graph(self.graph.blocks)
        except ValueError as e:
            print(f"Validation failed (add): {e}")
            self.graph.blocks = backup
        self.selected_id = block.id
        self.renderer.selected_id = block.id
        self.refresh()

    def clear(self):
        self.graph = BlockGraph()
        self.selected_id = None
        self.renderer.selected_id = None
        self.refresh()
        
    def refresh(self):
        LayoutEngine.calculate_dimensions(self.graph)
        self.renderer.selected_id = self.selected_id
        self.renderer.draw_graph(self.graph)
        if self.on_graph_changed:
            self.on_graph_changed()

    def delete_selected(self):
        if self.selected_id and self.selected_id in self.graph.blocks:
            self.delete_block(self.selected_id)

    def delete_block(self, block_id: str):
        block = self.graph.get_block(block_id)
        if not block:
            return
        if block.parent:
            p = self.graph.get_block(block.parent)
            if p:
                if p.next == block_id:
                    p.next = None
                if block_id in p.children:
                    p.children.remove(block_id)
                for k, v in list(p.inputs.items()):
                    if v == block_id:
                        del p.inputs[k]
        to_remove = []
        stack = [block_id]
        while stack:
            cid = stack.pop()
            if cid in to_remove:
                continue
            to_remove.append(cid)
            cb = self.graph.get_block(cid)
            if cb:
                if cb.next:
                    stack.append(cb.next)
                stack.extend(cb.children)
                stack.extend(cb.inputs.values())
        for cid in to_remove:
            self.graph.blocks.pop(cid, None)
        if self.selected_id in to_remove:
            self.selected_id = None
        self.refresh()

    def duplicate_block(self, block_id: str):
        orig = self.graph.get_block(block_id)
        if not orig:
            return
        nb = Block(orig.type, label=orig.label)
        nb.values = dict(orig.values)
        self.add_block(nb, orig.position[0] + 24, orig.position[1] + 24)

    def edit_block_values(self, block_id: str):
        block = self.graph.get_block(block_id)
        if not block or not block.definition:
            return
        b_def = block.definition
        if block.type == "math_number":
            cur = block.values.get("0", block.label or "0")
            val = simpledialog.askstring("Edit Number", "Value:", initialvalue=str(cur), parent=self.canvas)
            if val is not None:
                block.values["0"] = val.strip() or "0"
                self.refresh()
            return
        if not b_def.inputs:
            return
        for i, inp_kind in enumerate(b_def.inputs):
            key = str(i)
            if key in block.inputs:
                continue
            cur = block.values.get(key, "True" if inp_kind == "boolean" else "0")
            val = simpledialog.askstring(
                f"Edit {b_def.label} Input #{i + 1}",
                f"Enter {inp_kind} value for slot {i + 1}:",
                initialvalue=str(cur),
                parent=self.canvas,
            )
            if val is None:
                break
            block.values[key] = val.strip()
        self.refresh()

    def on_double_click(self, event):
        items = self.canvas.find_withtag("current")
        if not items:
            return
        block_id = self.renderer.get_block_from_item(items[0])
        if block_id:
            self.edit_block_values(block_id)

    def on_right_click(self, event):
        items = self.canvas.find_withtag("current")
        block_id = self.renderer.get_block_from_item(items[0]) if items else None
        if not block_id:
            return
        self.selected_id = block_id
        self.refresh()
        menu = tk.Menu(self.canvas, tearoff=0)
        menu.add_command(label="Edit Inputs...", command=lambda: self.edit_block_values(block_id))
        menu.add_command(label="Duplicate", command=lambda: self.duplicate_block(block_id))
        menu.add_separator()
        menu.add_command(label="Delete Block", command=lambda: self.delete_block(block_id))
        menu.tk_popup(event.x_root, event.y_root)
        
    def on_press(self, event):
        items = self.canvas.find_withtag("current")
        if not items:
            self.selected_id = None
            self.refresh()
            return
        block_id = self.renderer.get_block_from_item(items[0])
        if not block_id: return
        
        self.canvas.focus_set()
        self.selected_id = block_id
        self.dragging_id = block_id
        block = self.graph.get_block(block_id)
        
        # Unlink from parent visually and structurally when dragged
        if block.parent:
            backup = copy.deepcopy(self.graph.blocks)
            p_block = self.graph.get_block(block.parent)
            if p_block:
                if p_block.next == block_id: 
                    p_block.next = None
                if block_id in p_block.children: 
                    p_block.children.remove(block_id)
                for k, v in list(p_block.inputs.items()):
                    if v == block_id: 
                        del p_block.inputs[k]
            block.parent = None
            try:
                validate_block_graph(self.graph.blocks)
            except ValueError as e:
                print(f"Validation failed (detach): {e}")
                self.graph.blocks = backup
            
        self.drag_start_x = event.x - block.position[0]
        self.drag_start_y = event.y - block.position[1]
        
        # Move to front
        for item in self.renderer.item_ids.get(block_id, []):
            self.canvas.tag_raise(item)

        self.refresh()
        
    def on_drag(self, event):
        if not self.dragging_id: return
        block = self.graph.get_block(self.dragging_id)
        if not block: return
        
        block.position = (event.x - self.drag_start_x, event.y - self.drag_start_y)
        self.refresh()
        
        self.canvas.delete("snap_preview")
        snap = SnapEngine.find_snap(self.dragging_id, self.graph)
        if snap:
            # Ghost preview: show where the moving block will land
            m_block = self.graph.get_block(self.dragging_id)
            if m_block:
                # Calculate required top-left to align m_conn with t_conn
                # For now, just Highlight the target connector and show a ghost box
                tx, ty = snap["t_x"], snap["t_y"]
                
                # Highlight Connector
                if snap["type"] == "input":
                    self.canvas.create_oval(tx - 10, ty - 10, tx + 10, ty + 10, outline="#2ECC71", width=3, tags="snap_preview")
                else:
                    self.canvas.create_line(tx - 15, ty, tx + 45, ty, fill="#2ECC71", width=4, tags="snap_preview")
                
                # Ghost Box at target landing position
                # Statements snap top to target y
                m_w, m_h = m_block.size
                if snap["type"] in ["next", "child"]:
                    gx, gy = tx - 15, ty
                    self.canvas.create_rectangle(gx, gy, gx + m_w, gy + m_h, outline="#2ECC71", dash=(4,4), tags="snap_preview")
                elif snap["type"] == "input":
                    gx, gy = tx, ty - 18
                    self.canvas.create_rectangle(gx, gy, gx + m_w, gy + m_h, outline="#2ECC71", dash=(4,4), tags="snap_preview")
        
    def on_release(self, event):
        self.canvas.delete("snap_preview")
        if not self.dragging_id: return
        
        snap = SnapEngine.find_snap(self.dragging_id, self.graph)
        if snap:
            backup = copy.deepcopy(self.graph.blocks)
            SnapEngine.attach_blocks(self.dragging_id, snap, self.graph)
            try:
                validate_block_graph(self.graph.blocks)
            except ValueError as e:
                print(f"Validation failed (snap): {e}")
                self.graph.blocks = backup
            
        self.dragging_id = None
        self.refresh()

