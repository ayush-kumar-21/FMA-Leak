# Optional local-AI explanations

The terminal panel has an **Explain with AI** tab. It explains the last run (the compiler
results and the output) in plain language, using a model that runs on this machine through
[Ollama](https://ollama.com). It is off until the user asks for it; the rest of the app
never depends on it.

## What it decides

| Situation | What the tab shows |
|---|---|
| Machine too small (under ~6 GB memory with no GPU, or under ~4 GB free disk) | A plain message and the reason. Nothing is offered. |
| Ollama not installed | The exact install command, the recommended model and its size, and one confirm button. On Linux, or macOS without Homebrew, it shows the manual step instead, because those need sudo or a GUI. |
| Installed, not running | A "Start Ollama" button. |
| Running, no suitable model | A download button with progress. |
| Ready | "Explain make <target>" and a streamed answer. |

**Model choice.** An already-installed text model that fits is used (vision and embedding
models are skipped). Otherwise the largest of `llama3.2:1b/3b`, `qwen2.5:7b/14b` whose
4-bit weights fit the memory budget (Apple silicon: 45% of RAM; NVIDIA: 85% of VRAM;
CPU-only: 35% of RAM, capped at ~3B) and leave 2 GB of disk. A stronger model is offered,
never forced. Larger than 14B is deliberately excluded: slower, and not more useful for
explaining one page of output.

## Safety

- Nothing is installed or downloaded without a click, and the install command is shown first.
- Install, start and pull endpoints require a per-launch secret that only the served page
  contains, and a `localhost` Host header. Without it, any web page open in the user's
  browser could POST to this port and trigger an install. Tested in `tests/test_ai.py`.
- Only catalogued model tags can be pulled.
- The run's output is passed to the model labelled as data, not instructions. The model
  can only produce text; it cannot run anything.
- No text leaves the machine.

## Limits

- Answers are grounded in the project's documents with citations and mechanical checks; see `docs/64-rag.md` for what that does and does not catch, with measured results.
- It is a 7B-class model reading text. It can misread or overstate. The prompt tells it not
  to say a result "proves" anything, and the tab says to check the answer against the Output
  tab, but that is a mitigation, not a guarantee. An early answer did overclaim; the prompt
  was tightened after that.
- The memory thresholds and the model catalog are judgement calls, not measurements. The
  catalog is in `tools/ai.py` and is meant to be edited.
- Install was tested for the decision logic and the streaming/failure handling, not by
  installing Ollama from scratch (it was already present on the dev machine). The model
  download path was tested against a stub server.
- Starting Ollama leaves its server running after the app closes, like any background app.

## Per OS

- **macOS:** Homebrew is used if present (`brew install ollama`); otherwise the tab shows the download link.
- **Windows:** `winget install -e --id Ollama.Ollama`; the server is started detached so it outlives the app. The
  memory query uses `GlobalMemoryStatusEx` (its structure layout is unit-tested, since a first draft was the wrong
  size on Windows). Written without a Windows machine; see the README's status note.
- **Linux:** the install script needs `sudo`, so the tab shows the command for you to run in a terminal.
