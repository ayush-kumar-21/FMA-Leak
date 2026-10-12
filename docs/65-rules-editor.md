# The rules editor

Open it with the `</>` button in the top bar. You write real `Makefile` rules, press **Run** (or **Dry run** to
preview), and see the **path**: a diagram of your rules in dependency order that lights up as each one runs, numbered
in execution order, with the project files each rule's commands touched, and an ordered list of every command.

```make
report: build            # a rule: name, colon, prerequisites
	@echo "done"         # its recipe: one command per line, each starting with a TAB
```

What it gives you: line numbers; Tab inserts a real tab and Enter after a recipe line starts another; an instant
warning on the classic mistake (a recipe line indented with spaces) with a **Fix indentation** button; make's own
errors placed on the right editor line; example rules (one compiles the privacy-critical code with and without
contraction and counts the fused instructions: 6 against 0); a compiler selector (`$(GCC)`); an option to include
the project's Makefile, so your rules can use `$(GCC)`, `$(OUT)`, `$(CF)` and depend on `test`, `probe` and the rest.
Those project targets appear in the path as themselves.

## How the path is found

GNU make does not say which rule a command belongs to, and macOS ships make 3.81, which has no `--trace`. So each
rule gets one extra first recipe line, `@echo @@FMA_TARGET@@ $@`, which names the rule about to run (`$@` is the real
target, so pattern rules and rules named by variables work). The commands themselves are reported by
`tools/trace-shell`. The project's Makefile is marked the same way, as a copy, and a test checks the copy runs
exactly the commands the original does. The extra lines shift line numbers, so make's messages are mapped back to
the editor's.

## Safety, and what it does not do

These are **your commands, run as you, in the project folder**. Nothing sandboxes them, and the window says so.
What is done about it:
- The endpoint needs the per-launch secret that only the served page has, and a `localhost` Host header. Without
  them a web page open in your browser could post rules to this port and run commands (tested: no token, wrong
  token and a foreign Host are all refused before anything runs).
- A time limit (30 s, 2 min or 10 min), an output cap (2 MB), one run at a time, and a **Stop** that kills the
  whole process tree, not only `make`. Without the tree kill a stopped run hangs, because a grandchild keeps the
  output pipe open; that is tested by starting a grandchild with a unique sleep and checking it is gone.
- Goals are plain target names only (no `-f`, `VAR=x` and the like).
- Generated makefiles are deleted after each run, and stale ones left by a killed run are swept.

## Limits

- **Dry run is not "nothing runs".** make still evaluates `$(shell ...)` calls while reading the file, and runs
  lines that call `$(MAKE)`. Rules with side effects at parse time have them in a dry run too.
- Rules whose names contain variables or `%` appear on the diagram only when they run, not before.
- Dependency edges come from reading the rules, not from make's database; unusual syntax (multi-line `define`,
  conditionals that hide rules) is not drawn, though it still runs.
- The per-command step list needs the step trace. On Windows that needs MSYS2 `make` and `sh`; with another
  `make` the run and the path of rules still work, without the command list (the window says so).
- Windows is written for, not tested on: the process-tree kill (`taskkill /T`) and the platform choices are
  unit-tested by simulation. See the README's status note.
