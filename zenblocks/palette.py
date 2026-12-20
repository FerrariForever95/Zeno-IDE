import tkinter as tk
from tkinter import ttk
from .block_registry import BlockRegistry
from .block_types import Block
from .renderer import BlockRenderer
from .block_graph import BlockGraph
from .layout_engine import LayoutEngine

CATEGORY_COLORS = {
    "Control": "#FFAB19",
    "Logic": "#59C059",
    "Math": "#4C97FF",
    "Variables": "#FF8C1A",
    "UI Components": "#FF6680",
    "Graphics": "#9966FF",
    "Services": "#0FBD8C",
}

class PaletteController:
    """Manages the block palette UI and drag-and-drop to the workspace."""
    def __init__(self, parent_frame, workspace_controller):
        self.frame = parent_frame
        self.workspace = workspace_controller
        
        self.frame.rowconfigure(0, weight=1)
        self.frame.columnconfigure(0, weight=0, minsize=100) # Categories
        self.frame.columnconfigure(1, weight=1) # Blocks
        
        self.cat_frame = tk.Frame(self.frame, bg="#252526")
        self.cat_frame.grid(row=0, column=0, sticky="nsew")
        
        self.canvas_frame = tk.Frame(self.frame, bg="#1E1E1E")
        self.canvas_frame.grid(row=0, column=1, sticky="nsew")
        self.canvas_frame.rowconfigure(0, weight=1)
        self.canvas_frame.columnconfigure(0, weight=1)
        
        self.list_canvas = tk.Canvas(self.canvas_frame, bg="#1E1E1E", highlightthickness=0)
        self.list_canvas.grid(row=0, column=0, sticky="nsew")
        
        self.scrollbar = ttk.Scrollbar(self.canvas_frame, orient="vertical", command=self.list_canvas.yview)
        self.scrollbar.grid(row=0, column=1, sticky="ns")
        self.list_canvas.configure(yscrollcommand=self.scrollbar.set)
        
        self.renderer = BlockRenderer(self.list_canvas)
        self.renderer.scale = 0.8
        
        self.active_category = "Control"
        self.palette_blocks = []
        self.drag_data = None
        self.drag_window = None
        
        self.list_canvas.bind("<ButtonPress-1>", self.on_press)
        self.list_canvas.bind("<B1-Motion>", self.on_drag)
        self.list_canvas.bind("<ButtonRelease-1>", self.on_release)
        
        self.build_categories()
        self.refresh_blocks()
        
    def build_categories(self):
        for widget in self.cat_frame.winfo_children():
            widget.destroy()
            
        categories = ["Control", "Logic", "Math", "Variables", "UI Components", "Graphics", "Services"]
        
        for cat in categories:
            color = CATEGORY_COLORS.get(cat, "#AAAAAA")
            btn = tk.Label(self.cat_frame, text=cat, bg="#252526", fg=color, font=("Segoe UI", 9, "bold"), pady=10, cursor="hand2")
            btn.pack(fill="x")
            btn.bind("<Button-1>", lambda e, c=cat: self.select_category(c))
            
    def select_category(self, cat):
        self.active_category = cat
        self.refresh_blocks()
        
    def refresh_blocks(self):
        self.list_canvas.delete("all")
        self.palette_blocks.clear()
        
        all_defs = BlockRegistry.get_all()
        y_offset = 15
        
        # We need a stable ordering; currently dict items is insertion order, which is fine
        for b_type, b_def in all_defs.items():
            if b_def.category == self.active_category:
                b = Block(b_type)
                b.position = (15, y_offset)
                self.palette_blocks.append(b)
                
        # Draw all blocks via a temporary graph
        temp_graph = BlockGraph()
        for b in self.palette_blocks:
            temp_graph.add_block(b)
            
        LayoutEngine.calculate_dimensions(temp_graph)
        
        # Now that sizes are known, set vertical positions
        y_offset = 15
        for b in self.palette_blocks:
            b.position = (15, y_offset)
            y_offset += b.size[1] + 15
            
        self.renderer.draw_graph(temp_graph)
        
        # Calculate new y_offset for scrollregion
        self.list_canvas.configure(scrollregion=(0, 0, 200, y_offset + 20))

    def on_press(self, event):
        x = self.list_canvas.canvasx(event.x)
        y = self.list_canvas.canvasy(event.y)
        
        items = self.list_canvas.find_withtag("current")
        if not items: return
        
        block_id = self.renderer.get_block_from_item(items[0])
        if not block_id: return
        
        b = next((blk for blk in self.palette_blocks if blk.id == block_id), None)
        if not b: return
        
        self.drag_data = {
            "type": b.type,
            "label": b.label,
            "start_x": event.x_root,
            "start_y": event.y_root,
        }
        
        # Create a tiny custom toplevel window as a drag ghost
        self.drag_window = tk.Toplevel(self.frame)
        self.drag_window.wm_overrideredirect(True)
        self.drag_window.attributes('-alpha', 0.8)
        lbl = tk.Label(self.drag_window, text=b.label, bg=CATEGORY_COLORS.get(self.active_category, "#888"), fg="white", font=("Segoe UI", 9, "bold"), padx=10, pady=5)
        lbl.pack()
        
        self.drag_window.geometry(f"+{event.x_root+10}+{event.y_root+10}")

    def on_drag(self, event):
        if self.drag_window:
            self.drag_window.geometry(f"+{event.x_root+10}+{event.y_root+10}")
            
    def on_release(self, event):
        if self.drag_window:
            self.drag_window.destroy()
            self.drag_window = None
            
        if not self.drag_data: return
        
        # Check if dropped over workspace canvas
        wx = self.workspace.canvas.winfo_rootx()
        wy = self.workspace.canvas.winfo_rooty()
        ww = self.workspace.canvas.winfo_width()
        wh = self.workspace.canvas.winfo_height()
        
        if wx <= event.x_root <= wx + ww and wy <= event.y_root <= wy + wh:
            local_x = self.workspace.canvas.canvasx(event.x_root - wx)
            local_y = self.workspace.canvas.canvasy(event.y_root - wy)
            new_b = Block(self.drag_data["type"], label=self.drag_data["label"])
            self.workspace.add_block(new_b, local_x, local_y, auto_snap=True)
        elif (
            abs(event.x_root - self.drag_data.get("start_x", event.x_root)) < 6
            and abs(event.y_root - self.drag_data.get("start_y", event.y_root)) < 6
        ):
            n = len(self.workspace.graph.blocks)
            new_b = Block(self.drag_data["type"], label=self.drag_data["label"])
            self.workspace.add_block(new_b, 40 + (n % 5) * 20, 40 + (n % 6) * 44, auto_snap=False)
            
        self.drag_data = None
