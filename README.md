# PS5 SPRX ABI Spoofer

## Background / Research

While testing SPRX loading, I noticed something simple:
* Some `libSce*` libraries load fine in PS4 processes
A specific example was `libSceNotification` (used for native toast notifications)

Example error when loading a PS4 SPRX into a PS5 process:
```
### <217> ERROR: ABIVERSION mismatch. /data/etaHEN/fps.prx
[rtld] <217> ERROR self_load_shared_object:2321: B: res 0 (fps.prx)  val 0
```

At that point the goal was just to find *what actually differs* between the SPRX(s).

So I took three types of SPRX:

* PS4-native
* PS5-only
* Backwards-compatible (`libSceNotification`)

Then:

* Removed signatures
* Dumped raw binaries
* Compared ELF headers directly (byte-level)

The thing I had noticed was a variable named:
`EI_ABIVERSION`

From my testing and research (checked against the PS4 11.00 and PS5 4.03 system libraries):
```
0 = PlayStation 4 (built for PS4 hardware)
1 = PS4 processes on PS5 only (e.g. libSceAjm.sprx, while libSceAjm.native.sprx is 2)
2 = PS5 processes only
3 = Both PS4 and PS5 processes (most PS5 libraries, including libkernel)
```

Changing this value was enough to influence whether a module to load or be rejected by the loader.

### Code segment protection

Every PS5-built module has execute-only code (`--X`), while PS4-built modules have `R-X`.
A PS4-built SPRX with only the ABI changed is still rejected in a PS5 process:
```
[rtld] ERROR self_load_shared_object:2345: B: !!! R+X segment in native prx afr_abi3.prx (3)
```
For ABI 2 and 3 the tool also marks `R+X` code segments as execute-only. PS4-built code keeps its strings in the same pages, so the loader has to make that code readable again (`R-X`) after the module is loaded and before any of its code runs.

### PS4 plugins in PS5 games

Confirmed on PS5 4.03 with GoldHEN's AFR plugin in a PS5 title:

* **ABI 3 and execute-only code:** this tool does both.
* **Readable constants:** either the loader makes the code `R-X` after loading, or the plugin is linked with [`link_xo.x`](link_xo.x). That script moves `.rodata`, `.eh_frame` and `.eh_frame_hdr` out of the code segment into the read-only one, so the plugin needs nothing from the loader. It also stops the loader's `corrupted eh_frame_hdr or eh_frame` warning and makes unwinding work.
* **No PS4-only syscalls:** for example GoldHEN's syscall 500, which doesn't exist in PS5 games.
* **Hooks that don't read code:** PS5 game and system code is execute-only, so a hook can't read the bytes it replaces.
* **Loading without a debugger:** some PS5 titles stall or end themselves when ptrace attaches, so a loader for them should load without attaching.

A PS5-only (ABI 2) SPRX can be set to ABI 3 the same way for PS4 titles (untested); whether it runs depends on what it imports.

---

## Overview

A minimal Python utility for modifying the `EI_ABIVERSION` byte in a PlayStation `.sprx` (ELF) file, and the code segment flags when needed.
<br>
This will then allow a PS5 built SPRX to be loaded into a PS4 and 5 application and was used for etaHEN's FPS counter with a single library.

---

## Features

* Minimal and fast (ABI byte, plus segment flags for PS4-built code)
* No external dependencies
* Safe output (writes to a new file)
* Works on any ELF-based SPRX

---

## Installation

No installation required beyond Python 3.

```bash
python3 --version
```

---

## Usage

### Default (sets ABI to 3)

```bash
python3 spoof_abi.py yourfile.sprx
```

### Custom ABI Version

```bash
python3 spoof_abi.py yourfile.sprx --abi 4
```

Short flag:

```bash
python3 spoof_abi.py yourfile.sprx -a 2
```

### Keep R+X segments

```bash
python3 spoof_abi.py yourfile.sprx --keep-rx
```

---

## Output

The tool does **not overwrite the original file**.

Instead, it creates a new file:

```
originalname_abiX.sprx
```

Example:

```
libkernel.sprx -> libkernel_abi3.sprx
```

---

## Technical Breakdown

### ELF Header Structure

Every ELF file begins with a 16-byte `e_ident` array:

```
Offset  Size  Description
0x00    4     Magic (0x7F 'ELF')
0x04    1     EI_CLASS
0x05    1     EI_DATA
0x06    1     EI_VERSION
0x07    1     EI_OSABI
0x08    1     EI_ABIVERSION  <-- TARGET
```

### What This Tool Does

1. Scans the file for ELF magic (`\x7fELF`)
2. Calculates offset:

   ```
   abi_offset = elf_start + 8
   ```
3. Reads current ABI value
4. Replaces it with the user-provided value
5. For ABI 2 and up, clears the read flag on `R+X` `PT_LOAD` segments
6. Writes a new file with the modification

### Why Offset +8?

Because `EI_ABIVERSION` is defined as the 9th byte (index 8) in the ELF identification array.

---

## Example Execution

```bash
python3 spoof_abi.py libSceExample.sprx -a 4
```

Output:

```
Changed ABI: 3 -> 4 (offset 0x8)
Saved as: libSceExample_abi4.sprx
Size: 1,234,567 bytes
```

---

## Error Handling

| Error                | Cause                        |
| -------------------- | ---------------------------- |
| ELF header not found | File is not a valid ELF/SPRX |
| ABI must be 0-255    | Invalid argument             |
| File not found       | Invalid path                 |
