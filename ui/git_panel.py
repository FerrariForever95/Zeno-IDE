"""
git_panel.py — Git Integration panel: status, diff, commit, branches,
pull, push, stash, history.
"""

import threading
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

from core.git_integration import GitIntegration, GitError
from core.logging_util import get_logger
from core.paths import IDE_THEMES, get_ide_theme

log = get_logger("git_panel")


class GitPanel(ttk.Frame):
    def __init__(self, parent, repo_root):
        super().__init__(parent)
        self.git = GitIntegration(repo_root)

        self.rowconfigure(2, weight=1)
        self.columnconfigure(0, weight=1)

        top = ttk.Frame(self)
        top.grid(row=0, column=0, sticky="ew", padx=8, pady=8)
        self.branch_label = ttk.Label(top, text="Branch: —", font=("Segoe UI", 10, "bold"))
        self.branch_label.pack(side="left")

        for text, cmd in [
            ("Refresh", self.refresh),
            ("Pull", self._pull),
            ("Push", self._push),
            ("Commit", self._commit),
            ("Stash", self._stash),
            ("Stash Pop", self._stash_pop),
            ("Branches", self._show_branches),
            ("History", self._show_history),
        ]:
            ttk.Button(top, text=text, command=cmd).pack(side="left", padx=2)

        # Status list
        mid = ttk.Frame(self)
        mid.grid(row=1, column=0, sticky="ew", padx=8)
        ttk.Label(mid, text="Changed Files:", font=("Segoe UI", 9, "bold")).pack(anchor="w")

        t = IDE_THEMES[get_ide_theme()]
        self.status_list = tk.Listbox(self, height=8, bg=t["editor_bg"], fg=t["editor_fg"],
                                       selectbackground=t["select_bg"], selectforeground=t["select_fg"],
                                       font=("Consolas", 10))
        self.status_list.grid(row=2, column=0, sticky="nsew", padx=8, pady=(0, 4))
        self.status_list.bind("<<ListboxSelect>>", self._on_select_file)

        ttk.Label(self, text="Diff:", font=("Segoe UI", 9, "bold")).grid(row=3, column=0, sticky="w", padx=8)
        self.diff_text = tk.Text(self, height=10, bg=t["console_bg"], fg=t["console_fg"],
                                  font=("Consolas", 10), wrap="none")
        self.diff_text.grid(row=4, column=0, sticky="nsew", padx=8, pady=(0, 8))
        self.rowconfigure(4, weight=1)

        self.refresh()

    def _safe(self, fn, *args, success_msg=None, **kwargs):
        try:
            result = fn(*args, **kwargs)
            if success_msg:
                messagebox.showinfo("Git", success_msg)
            return result
        except GitError as e:
            messagebox.showerror("Git Error", str(e))
            log.error(str(e))
            return None

    def _run_async(self, fn, *args, on_done=None, success_msg=None, **kwargs):
        """Run a GitIntegration call off the UI thread so network ops don't freeze Tkinter."""
        def worker():
            try:
                res = fn(*args, **kwargs)
                def finish():
                    if success_msg:
                        messagebox.showinfo("Git", success_msg)
                    if on_done:
                        on_done(res)
                self.after(0, finish)
            except GitError as e:
                err = str(e)
                log.error(err)
                self.after(0, lambda msg=err: messagebox.showerror("Git Error", msg))
        threading.Thread(target=worker, daemon=True).start()

    def refresh(self):
        if not self.git.is_repo():
            self.branch_label.configure(text="Not a git repository")
            return
        def load():
            branch = self.git.current_branch()
            statuses = self.git.status()
            return branch, statuses

        def apply(data):
            branch, statuses = data
            if branch:
                self.branch_label.configure(text=f"Branch: {branch}")
            self.status_list.delete(0, "end")
            for s in statuses:
                self.status_list.insert("end", f"[{s.status:>2}] {s.path}")

        self._run_async(load, on_done=apply)

    def _on_select_file(self, event=None):
        sel = self.status_list.curselection()
        if not sel:
            return
        line = self.status_list.get(sel[0])
        path = line.split("] ", 1)[-1]
        def apply(diff):
            self.diff_text.delete("1.0", "end")
            self.diff_text.insert("1.0", diff or "(no diff — possibly an untracked file)")
        self._run_async(self.git.diff, path, on_done=apply)

    def _pull(self):
        self.branch_label.configure(text="Git: pulling...")
        self._run_async(
            self.git.pull,
            on_done=lambda out: (messagebox.showinfo("Git Pull", out or "Already up to date."), self.refresh()),
        )

    def _push(self):
        self.branch_label.configure(text="Git: pushing...")
        self._run_async(
            self.git.push,
            on_done=lambda out: (messagebox.showinfo("Git Push", out or "Pushed."), self.refresh()),
        )

    def _commit(self):
        msg = simpledialog.askstring("Commit", "Commit message:")
        if not msg:
            return
        self._run_async(self.git.commit, msg, success_msg="Committed successfully.", on_done=lambda _: self.refresh())

    def _stash(self):
        msg = simpledialog.askstring("Stash", "Stash message (optional):") or ""
        self._run_async(self.git.stash, msg, success_msg="Changes stashed.", on_done=lambda _: self.refresh())

    def _stash_pop(self):
        self._run_async(self.git.stash_pop, success_msg="Stash popped.", on_done=lambda _: self.refresh())

    def _show_branches(self):
        branches = self._safe(self.git.branches) or []
        win = tk.Toplevel(self)
        win.title("Branches")
        win.geometry("300x300")
        lb = tk.Listbox(win, bg="#1e1e1e", fg="#d4d4d4")
        lb.pack(fill="both", expand=True, padx=8, pady=8)
        for b in branches:
            lb.insert("end", b)

        def checkout():
            sel = lb.curselection()
            if sel:
                self._safe(self.git.checkout_branch, lb.get(sel[0]), success_msg="Checked out.")
                self.refresh()
                win.destroy()

        ttk.Button(win, text="Checkout Selected", command=checkout).pack(pady=4)

    def _show_history(self):
        commits = self._safe(self.git.history) or []
        win = tk.Toplevel(self)
        win.title("Commit History")
        win.geometry("600x400")
        text = tk.Text(win, bg="#0c0c0c", fg="#d4d4d4", font=("Consolas", 10))
        text.pack(fill="both", expand=True, padx=8, pady=8)
        for c in commits:
            text.insert("end", f"{c['hash'][:8]}  {c['date']}  {c['author']:<20} {c['message']}\n")
        text.configure(state="disabled")
