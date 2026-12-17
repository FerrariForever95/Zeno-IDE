import math

class SnapEngine:
    THRESHOLD = 20

    @staticmethod
    def distance(p1, p2):
        return math.hypot(p2[0] - p1[0], p2[1] - p1[1])

    @staticmethod
    def find_snap(moving_id: str, graph) -> dict | None:
        """
        Attempts to find a valid snap connection for the moving_id based on Connectors.
        Returns a dict: {"target": target_id, "type": "next" | "child" | "input", "input_name": key}
        """
        moving_block = graph.get_block(moving_id)
        if not moving_block or not moving_block.connectors:
            return None

        best_snap = None
        min_dist = SnapEngine.THRESHOLD

        # Map moving block connector kind to compatible target connector kinds
        valid_pairs = {
            'top_statement': ['bottom_statement', 'body_slot'],
            'bottom_statement': ['top_statement'],
            'value_output': ['value_input'],
            'boolean_output': ['boolean_input']
        }

        for target_id, target_block in graph.blocks.items():
            if target_id == moving_id:
                continue
                
            for m_conn in moving_block.connectors:
                for t_conn in target_block.connectors:
                    if t_conn.kind in valid_pairs.get(m_conn.kind, []):
                        dist = SnapEngine.distance((m_conn.x, m_conn.y), (t_conn.x, t_conn.y))
                        if dist < min_dist:
                            # Verify target is not already occupied
                            if t_conn.kind == 'bottom_statement' and target_block.next: continue
                            if t_conn.kind == 'body_slot' and target_block.children: continue
                            if t_conn.kind in ['value_input', 'boolean_input'] and target_block.inputs.get(t_conn.name): continue

                            min_dist = dist
                            snap_type = "next"
                            if t_conn.kind == 'body_slot': 
                                snap_type = 'child'
                            elif 'input' in t_conn.kind: 
                                snap_type = 'input'
                                
                            best_snap = {
                                "target": target_id,
                                "type": snap_type,
                                "input_name": t_conn.name,
                                "t_x": t_conn.x,
                                "t_y": t_conn.y
                            }

        return best_snap

    @staticmethod
    def attach_blocks(moving_id: str, snap: dict, graph):
        moving_block = graph.get_block(moving_id)
        target_block = graph.get_block(snap["target"])
        if not moving_block or not target_block:
            return

        moving_block.parent = target_block.id

        if snap["type"] == "next":
            target_block.next = moving_id
        elif snap["type"] == "child":
            target_block.children.append(moving_id)
        elif snap["type"] == "input":
            input_name = snap.get("input_name", "0")
            target_block.inputs[input_name] = moving_id
