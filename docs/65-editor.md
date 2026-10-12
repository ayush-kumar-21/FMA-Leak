# Editor mode

The `</>` button in the top bar turns the whole window into an editor; press it again to go back to the graph. The
button stays where it is and shows whether you are in editor mode.

## What is in it

- **A workspace**: the folder you are editing, shown as an explorer with folders and subfolders. Click a folder to
  open it, a file to open it in a tab. Right-click (or the buttons above the tree) to make a file or folder, rename
  (F2) or delete (Del). Deleting moves the item into `.fma-trash/` inside the workspace, so it can be recovered.
- **The project menu** (the name at the top of the explorer): **Open existing project...** browses to any folder on
  this computer (folders with a Makefile are marked); **New project...** makes a folder from a template (Make rules,
  a C program with a Makefile, or an empty folder) at a location you choose; recent projects are listed, and this
  project (FMA-Leak) is always one click away.
- **Tabs and saving**: several files open at once; a dot marks unsaved changes; Cmd/Ctrl+S saves. Closing a tab or
  switching project with unsaved changes asks first. If another program changed the file since you opened it, you
  are asked whether to overwrite, reload, or cancel instead of silently losing either version.
- **Run**: runs the open Makefile's rules in the workspace folder and shows the **path**: a diagram of the rules in
  dependency order, lighting up as each runs, numbered in execution order, with the files each rule's commands
  touched, and an ordered list of every command. **Dry run** shows the commands without executing them. Make's
  errors are placed on the right line of your file. Typing a Makefile also gets: a Tab key that inserts a Tab, Enter
  after a rule line starting its first command, an instant warning for the classic spaces-instead-of-Tab mistake,
  and a Fix indentation button.

## The graph shows the project you opened

Create or open a project in the editor, then press `</>` again: the graph view now shows **that project** instead of
FMA-Leak. A **Graph** switch at the top of the Run panel flips between the two. The project's graph has its files
(coloured by kind), `#include` and Python-import edges between them, and its Makefile's targets (`make hello`, ...)
with links to the files they depend on and the files their commands touch. Its **targets become the Run buttons**
(the first is the default). Running one uses the same live view as the FMA-Leak experiments: each rule and each
command lights up in order with numbered hops, the Execution trace lists them, and the output, compiler selection
and multi-compiler comparison all work. Under the hood a run goes through the same rules engine as the editor's Run,
so what lights up is what actually executed (a rule that is already up to date is correctly skipped).

What changes in this view: the pipeline panel (it explains FMA-Leak) and the Explain with AI tab (it answers from
FMA-Leak's documents) are hidden. **Detailed results are kept per project**, so one project's runs are never shown for
the other (an earlier version showed FMA-Leak's stale results under a different project). For a regular project the
tab shows: the run summary per compiler, **Rules that ran** (in order, with each rule's commands and the files they
touched), the **Output** the commands printed, and any `label: value` lines found in it. FMA-Leak's own experiments
keep their charts. A project's results are not saved across reloads.
The graph is bounded (the first 400 files) and only the root Makefile is read.

## Safety

The page can read and write files on this computer, so:
- Every `/fs/*` request needs the per-launch secret that only the served page has, and a `localhost` Host header.
  Without them a web page open in your browser could read or overwrite your files through this port. (Tested: no
  token, wrong token and foreign Host are all refused before any file is touched.)
- Every path is resolved (symlinks followed) and must land **inside the open workspace**. `..`, absolute paths,
  drive letters, NUL bytes and symlinks that point outside are refused; a symlink can be deleted without touching
  what it points at. (Tested, including with the check removed to confirm the tests fail.)
- The folder picker lists **folder names only**, never file contents.
- Files over 2 MB, binary files and files that are not UTF-8 are not opened (saving them as text would corrupt
  them). Line endings (CRLF) and a byte-order mark are preserved on save. Saves are atomic (write a temporary file,
  then replace), so a crash never leaves a half-written file, and the executable bit is kept.
- Run executes **your commands, as you, in the workspace**. Nothing sandboxes them, and the window says so. Runs are
  bounded (time limit, output cap, one at a time), and Stop kills the whole process tree. Generated makefiles go to
  the system temp folder, so your project never gets a `.build/` or a stray file from this tool.

## How the path is found

GNU make does not say which rule a command belongs to, and macOS ships make 3.81, which has no `--trace`. So each
rule gets one extra first recipe line, `@echo @@FMA_TARGET@@ $@`, which names the rule about to run. The commands
themselves are reported by `tools/trace-shell`. The extra lines shift line numbers, so make's messages are mapped
back to the file's own.

## Limits

- It is a plain text area: **no syntax highlighting, no find/replace, no autocomplete**, and the undo history is
  lost when you switch tabs. It is for editing Makefiles and small sources next to the graph, not a replacement for
  an IDE.
- **Dry run is not "nothing runs"**: make still evaluates `$(shell ...)` calls and runs lines that call `$(MAKE)`.
- Dependency edges are read from the rules, not from make's database; rules named with variables or `%` appear on
  the diagram only when they run; `define` blocks and conditionals that hide rules are not drawn (they still run).
- Matching commands to files uses file names only, and scans at most 5,000 files for 1.5 s.
- Moving a file means renaming it to a new path; there is no drag and drop.
- **Windows** is written for, not tested on: path handling uses the server's separator and lists drives, and the
  process-tree kill uses `taskkill /T`, all unit-tested by simulation. The per-command list needs MSYS2 `make`
  and `sh`. See the README's status note.
