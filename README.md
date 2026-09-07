# Zeno OS IDE

A professional, cross-platform IDE for Zeno OS development, built with
Python + Tkinter. Replaces `builder1.sh` with a modular GUI application.

## Running

```bash
# Requires Python 3.9+ and tkinter (usually preinstalled; on Debian/Ubuntu:
# sudo apt-get install python3-tk)

cd zeno_ide
python3 main.py

# Or point at a specific repo:
ZENO_REPO=/home/shanmukh/OSBuild python3 main.py
```

The repo path is remembered in `~/.zeno_ide/ide_settings.json` after first
run (via **File → Change Repository...**).

## Architecture

```
zeno_ide/
├── main.py                  # App entry point, wires all modules together
├── core/                     # Backend — no Tkinter imports, independently testable
│   ├── paths.py              # Repo layout, IDE settings paths
│   ├── logging_util.py       # Structured logging (file + live UI sink)
│   ├── config_manager.py     # Build Configuration + Board Configuration Manager
│   ├── workspace_manager.py  # Temporary include/exclude of files from builds
│   ├── build_engine.py       # Async build runner (make/idf.py), streams output
│   ├── firmware_manager.py   # Post-build firmware snapshot (Firmware Management)
│   ├── git_integration.py    # git status/diff/commit/branches/pull/push/stash
│   ├── toolchain_manager.py  # ESP-IDF / Python / MicroPython toolchain detection
│   ├── diagnostics.py        # Environment diagnostics checks
│   └── plugin_api.py         # Plugin discovery/loading
├── ui/                        # Tkinter widgets, one per panel
│   ├── project_explorer.py
│   ├── editor.py              # Tabs, syntax highlighting, split view, find/replace
│   ├── config_panel.py        # Visual settings editor for build/board config
│   ├── console_panel.py       # Build Output / Terminal / Serial Monitor tabs
│   ├── git_panel.py
│   ├── toolchain_panel.py     # Toolchain status + Diagnostics Mode
│   └── firmware_panel.py      # Saved firmware snapshot browser
└── plugins/
    └── sample_notes_plugin.py # Example plugin — copy this pattern for new tools
```

## Feature status

| Feature                                   | Status                                          |
|--------------------------------------------|--------------------------------------------------|
| Project explorer + file management         | Working (open/new/rename/delete, context menu)   |
| Code editor (tabs, highlighting, split, find/replace) | Working (Python/C/Makefile/JSON highlighting) |
| Build Configuration Manager                | Working (feature toggles per profile, JSON-persisted) |
| Board Configuration Manager                 | Working (flash size, PSRAM, partitions, opt flags, compiler, sdkconfig overrides) |
| Development Workspace (include/exclude)     | Working (persisted exclude-list, greys out tree items) |
| Named build profiles                        | Working (Development/Debug/Release/Minimal/Experimental/Custom) |
| Build output console                        | Working (live streamed subprocess output) |
| Integrated terminal                         | Working (command execution, not a full PTY) |
| Serial monitor                              | Working if `pyserial` installed; graceful message otherwise |
| Git integration                             | Working (status/diff/commit/branches/pull/push/stash/history) |
| Toolchain manager                           | Working (detection); ESP-IDF env loading via export.sh |
| Diagnostics mode                            | Working (checks only; auto-repair hooks are stubbed) |
| Firmware Management (post-build snapshot)   | Working — see below |
| Plugin architecture                          | Working — drop a `ZenoPlugin` subclass into `plugins/` |

## Firmware Management

After every successful build, the IDE prompts for a firmware name and creates:

```
FerrariForever95/CoreData/firmware/<firmware-name>/
├── bootloader.bin
├── partition-table.bin
├── micropython.bin
├── sdkconfig
├── build.log
├── build_config.json     # the active build profile at build time
└── manifest.json         # timestamps, git commit/branch, IDF version, sizes
```

This folder is created next to the repo root (sibling of `OSBuild/`), per spec.

## Extending

Add a new tool/panel without touching core code:

```python
# plugins/my_plugin.py
from core.plugin_api import ZenoPlugin

class MyPlugin(ZenoPlugin):
    name = "My Tool"
    def build_panel(self, parent):
        import tkinter as tk
        frame = tk.Frame(parent)
        tk.Label(frame, text="Hello").pack()
        return frame
```

It will appear as a new tab in the right-hand tool panel automatically on
next launch. The `self.context` dict gives access to `layout`,
`config_manager`, `workspace_manager`, `build_engine`, and
`firmware_manager`.

## Known limitations / next steps

- `build_engine.py`'s make command assumes `ZENO_FEATURE_*` / `OPT=` style
  variables — align these with your actual Makefile/CMake variable names.
- Diagnostics auto-repair actions are detection-only right now; wire up
  `repair_fn` callbacks for one-click fixes (e.g. auto-load ESP-IDF).
- Terminal tab runs one-shot commands rather than a persistent shell/PTY;
  fine for build/tool commands, less so for long-running interactive tools.
- Auto-completion in the editor is not yet implemented (highlighting,
  tabs, split, and search/replace are); consider `jedi` for Python
  completion as a next iteration.
