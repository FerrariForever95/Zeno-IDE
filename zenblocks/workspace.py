import tkinter as tk
import copy
from .block_graph import BlockGraph, validate_block_graph
from .snap_engine import SnapEngine
from .layout_engine import LayoutEngine
from .renderer import BlockRenderer

class WorkspaceController:
    """Manages canvas events, drag and drop, and orchestrates engines."""
    def __init__(self, parent_frame):
        self.frame = parent_frame
        
        self.canvas = tk.Canvas(self.frame, bg="#1a1a1a", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        
        self.graph = BlockGraph()
        self.renderer = BlockRenderer(self.canvas)
        
        self.dragging_id = None
        self.drag_start_x = 0
        self.drag_start_y = 0
        
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        
    def add_block(self, block, x=100, y=100):
        block.position = (x, y)
        backup = copy.deepcopy(self.graph.blocks)
        self.graph.add_block(block)
        try:
            validate_block_graph(self.graph.blocks)
        except ValueError as e:
            print(f"Validation failed (add): {e}")
            self.graph.blocks = backup
        self.refresh()

    def clear(self):
        self.graph = BlockGraph()
        self.refresh()
        
    def refresh(self):
        LayoutEngine.calculate_dimensions(self.graph)
        self.renderer.draw_graph(self.graph)
        
    def on_press(self, event):
        items = self.canvas.find_withtag("current")
        if not items: return
        block_id = self.renderer.get_block_from_item(items[0])
        if not block_id: return
        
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

