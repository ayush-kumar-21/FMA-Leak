# Choosing a compiler

`make compilers` lists every C compiler on this machine; the graph UI (`make app`)
shows the same list as checkboxes. Tick one or several, then press any Run button:
the target runs on each in turn and the results are listed per compiler.

## How discovery works

It scans `PATH` and the places toolchains install to (Homebrew, Xcode and the
Command Line Tools, `/usr/lib/llvm-*`, `/opt/*`, Nix, MSYS2, LLVM for Windows).
Names are matched strictly, so `tccutil`, `gcc-ar`, `ccmake` and `clang-format`
are not mistaken for compilers. Then each one is **used**, not trusted by name:

| step | what it learns |
|---|---|
| `--version`, `-dumpmachine` | what it really is. Apple ships clang as `gcc`. |
| fingerprint (clang resource dir, GCC libgcc path) | `cc`, `gcc`, `clang`, `llvm-gcc` that forward to one install become one entry |
| compile, link and **run** a program using MPFR | whether it can build this project; a cross-compiler compiles but its output cannot run here |
| `-O2 -S` on `a*b+c` | whether it fuses a multiply-add by default |

A compiler that fails is listed as unusable **with the compiler's own error**, not
dropped. On macOS a toolchain called directly (not through the `/usr/bin` shim) has
no default SDK, so `SDKROOT` is supplied for clang; without it Command Line Tools'
own `cc` fails with "'stdio.h' file not found".

## What it found here (Apple Silicon, 3 distinct toolchains)

| toolchain | FMA at -O2 | `make matrix`: first -O level that fuses |
|---|---|---|
| Apple clang 21 (Xcode; `cc`, `gcc`, `clang`, `llvm-gcc`) | yes | **-O0** |
| Apple clang 21 (Command Line Tools) | yes | **-O0** |
| GCC 16.2 (Homebrew) | yes | **-O2** |

`test`, `probe`, `oracle`, `check`, `matrix` and `certified` all passed on all three
(5 targets x 3 compilers, plus `test`). The substantive result is the last column:
**clang fuses even at -O0, GCC only from -O2**, so a debug build under clang is not
a contraction-free build. This was previously noted in `tools/matrix.sh` as a
property of clang; it is now measured per compiler on this machine.

## Limits

- Only compilers in `PATH` or the directories above are found. One installed
  elsewhere needs to be added to `PATH`.
- MSVC `cl` is not supported (the Makefiles assume a GCC/clang-style driver).
- Cross-compilers are detected and reported unusable: the tests run their binaries.
- Runs are serialized: they share `.build/`, which the Python tests read.
- Only GCC and Apple clang on arm64 have actually been run. Intel, NVIDIA, TinyCC
  and Zig are recognized by name and banner but untested here.

## Windows

Discovery looks in `C:\msys64\{mingw64,ucrt64,clang64}\bin`, `C:\Program Files\LLVM\bin` and `C:\MinGW\bin` as well as
PATH, matches `*.exe` names, and puts each compiler's own folder on PATH while probing it: MinGW programs load
`libmpfr`/`libgmp` from there, and without it the probe program cannot start. `cl.exe` is listed as unsupported. A
compiler whose path contains a space is listed as unusable with that reason (the Makefiles expand `$(GCC)`
unquoted). Compiler paths are passed to `make` with forward slashes.

Tested by simulating Windows (`tests/test_plat.py`); not yet by a real Windows run (see the README).
