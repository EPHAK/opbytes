# opbytes

Type an Intel-syntax x86 instruction to see its machine-code bytes. Common register-to-register instructions also get a byte-by-byte explanation.

Requires Python 3.8+ and GNU binutils for x86 on Linux. Run from the checkout with `./opbytes`, or install with `install -Dm755 opbytes ~/.local/bin/opbytes` if that directory is on your PATH.

```console
$ opbytes 'xor edi, edi'
31 FF  (2 bytes)
  31  XOR with a 32-bit source register
  FF  11 | 111 | 111  =  register mode | source edi | destination edi
```

Run `opbytes` for an interactive prompt, or `opbytes table` for the 32-bit XOR register table. The default mode is 64-bit. Use `--bits 16` or `--bits 32` to change it. Each lookup assembles one instruction independently. Symbols that require linking cannot be resolved.
