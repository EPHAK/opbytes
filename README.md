# opbytes

Type Intel-syntax x86 instructions to see their machine-code bytes. Common register-to-register instructions also get a byte-by-byte explanation.

Requires Python 3.8+ and GNU binutils for x86 on Linux. Run from the checkout with `./opbytes`, or install with `install -Dm755 opbytes ~/.local/bin/opbytes` if that directory is on your PATH.

```console
$ opbytes 'xor edi, edi'
31 FF  (2 bytes)
  31  XOR with a 32-bit source register
  FF  11 | 111 | 111  =  register mode | source edi | destination edi
```

Run `opbytes` for an interactive prompt, or `opbytes table` for the 32-bit XOR register table. The default mode is 64-bit. Use `--bits 16` or `--bits 32` to change it. Symbols outside the assembled code cannot be resolved.

## Several instructions

Separate instructions with `;` to assemble them together. Labels in the same code work. The output lists each instruction, then the whole byte string.

```console
$ opbytes 'xor esi, esi; push rsi; mov rdi, rsp'
     0  31 F6     xor esi,esi
     2  56        push rsi
     3  48 89 E7  mov rdi,rsp

31 F6 56 48 89 E7  (6 bytes)
"\x31\xf6\x56\x48\x89\xe7"
```

Use `-f FILE` (or `-f -` for stdin) to assemble a whole file. Comments, labels and directives such as `.string` are allowed there.

## Bad bytes

Without `--bad`, opbytes prints the bytes as assembled and flags nothing. `--bad` takes the bytes a challenge forbids, such as `00,0a,48`. Instructions that contain them are marked, and opbytes lists equivalent forms without them.

```console
$ opbytes --bad 48 'mov rdi, rsp'
48 89 E7  (3 bytes)

Has 48. Equivalent forms without 48:
    2  54 5F  push rsp; pop rdi  (uses stack)
```

With several instructions or a file, every instruction that contains a bad byte gets its shortest clean replacement, or `no replacement known`. Your instruction is labelled `yours:` and each suggestion `try:`.

```console
$ opbytes --bad 00,48 'mov rax, 59; mov rdi, rsp; syscall'
...
Forms without 00 48 (--bad):
  yours: mov rax, 59  ->  48 C7 C0 3B 00 00 00  (7 bytes, has 00 48)
    try: push 59; pop rax  ->  6A 3B 58  (3 bytes, -4)  uses stack
  yours: mov rdi, rsp  ->  48 89 E7  (3 bytes, has 48)
    try: push rsp; pop rdi  ->  54 5F  (2 bytes, -1)  uses stack
```

## Equivalent forms

`-o` lists other instruction sequences that leave the destination register with the same value, sorted by size. Each form is assembled, so the bytes shown are real. The notes say how a form differs from the original: whether it uses the stack or changes or skips the flags. Nothing is filtered or flagged unless `--bad` is given.

```console
$ opbytes -o 'mov rax, 59'
48 C7 C0 3B 00 00 00  (7 bytes)

Equivalent forms, shortest first:
  size  vs  bytes                 instructions              notes
     3  -4  6A 3B 58              push 59; pop rax          uses stack
     4  -3  31 C0 B0 3B           xor eax, eax; mov al, 59  changes flags
     5  -2  B8 3B 00 00 00        mov eax, 59
     7   =  48 C7 C0 3B 00 00 00  mov rax, 59               original
```

With several instructions or a file, `-o` lists the shortest form for each instruction it knows, and with `--bad` also the shortest form without those bytes. It covers constants loaded into a register, zeroing idioms, register copies, `add`/`sub` by 1 or 128, and `cmp reg, 0`. Run the tests with `python3 -m unittest discover -s tests`. They also execute every form on x86-64 Linux and check that it matches the original.
