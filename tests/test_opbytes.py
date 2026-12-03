import contextlib
import ctypes
import importlib.machinery
import importlib.util
import io
import platform
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
loader = importlib.machinery.SourceFileLoader("opbytes", str(ROOT / "opbytes"))
spec = importlib.util.spec_from_loader("opbytes", loader)
opbytes = importlib.util.module_from_spec(spec)
loader.exec_module(opbytes)


def output(source, bits=64, optimizing=False, bad=None):
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        opbytes.show(source, bits, optimizing, bad)
    return buffer.getvalue()


class Encoding(unittest.TestCase):
    def test_single_instructions(self):
        for source, expected in [("xor edi, edi", "31 FF"), ("syscall", "0F 05"),
                                 ("mov rax, 59", "48 C7 C0 3B 00 00 00"), ("push rax", "50")]:
            self.assertEqual(opbytes.assemble([source], 64).hex(" ").upper(), expected)

    def test_single_output_unchanged(self):
        self.assertEqual(output("xor edi, edi").splitlines()[0], "31 FF  (2 bytes)")

    def test_several_instructions(self):
        text = output("xor esi, esi; push rsi; mov rdi, rsp")
        self.assertIn("31 F6 56 48 89 E7  (6 bytes)", text)
        self.assertIn('"\\x31\\xf6\\x56\\x48\\x89\\xe7"', text)

    def test_labels_resolve(self):
        self.assertIn("B9 05 00 00 00 FF C9 75 FC  (9 bytes)", output("mov ecx, 5; top: dec ecx; jnz top"))

    def test_nothing_flagged_without_bad(self):
        text = output("mov ecx, 5; nop", optimizing=True)
        self.assertNotIn("<-", text)
        self.assertNotIn("Bad bytes", text)
        self.assertNotIn("has 00", output("mov rax, 59", optimizing=True))
        self.assertNotIn("not eax", output("mov rax, 59", optimizing=True))

    def test_file_with_directives(self):
        text = output('lea rdi, [rip+msg]\nret  # done\nmsg: .string "hi"\n')
        self.assertIn("68 69 00  (11 bytes)", text)

    def test_rejected_input(self):
        for source in ("call foo", ".byte 1", "nop # comment", ""):
            with self.assertRaises(ValueError):
                opbytes.check(source)
                opbytes.build(source, 64)


class Optimizer(unittest.TestCase):
    def forms(self, instruction, bits=64):
        return {data.hex(" ").upper(): "; ".join(lines)
                for lines, data, notes in opbytes.alternatives(instruction, bits)}

    def test_known_rewrites(self):
        cases = [("mov rax, 59", "6A 3B 58"), ("mov rax, 59", "31 C0 B0 3B"),
                 ("mov rdi, rsp", "54 5F"), ("xor rax, rax", "31 C0"),
                 ("mov rax, -1", "48 83 C8 FF"), ("add rbx, 1", "48 FF C3"),
                 ("sub rcx, 128", "48 83 C1 80"), ("cmp eax, 0", "85 C0"),
                 ("mov eax, 1", "31 C0 40"), ("mov eax, 59", "6A 3B 58")]
        for instruction, expected in cases[:-2]:
            self.assertIn(expected, self.forms(instruction), instruction)
        for instruction, expected in cases[-2:]:
            self.assertIn(expected, self.forms(instruction, 32), instruction)

    def test_null_free_forms_have_no_null(self):
        for instruction in ("mov rax, 0x68732f6e69622f", "mov eax, 0x10ff", "mov r8, 0x100"):
            rows = opbytes.alternatives(instruction, 64, {0})
            self.assertTrue(any(0 not in data for lines, data, notes in rows[1:]), instruction)

    def test_nothing_for_unknown(self):
        self.assertEqual(opbytes.candidates("syscall", 64), [])


class BadBytes(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(opbytes.byteset("00,0a 48"), {0, 0x0A, 0x48})
        self.assertEqual(opbytes.byteset("\\x00\\x0a"), {0, 0x0A})
        for text in ("zz", "1ff", ""):
            with self.assertRaises(Exception):
                opbytes.byteset(text)

    def test_clean_forms_avoid_every_bad_byte(self):
        for bad in ({0}, {0, 0x0A}, {0, 0x48}, {0xFF}, {0, 0xFF, 0xFE}):
            for instruction in ("mov eax, 10", "mov rax, 59", "mov rdi, rsp", "mov eax, 0x10ff",
                                "mov rax, 0x68732f6e69622f", "xor rax, rax"):
                for lines, data, notes in opbytes.alternatives(instruction, 64, bad)[1:]:
                    hit = opbytes.found(data, bad)
                    self.assertEqual(bool(hit), any(n.startswith("has ") for n in notes))

    def test_single_instruction(self):
        text = output("mov rdi, rsp", bad={0x48})
        self.assertIn("Has 48. Equivalent forms without 48:", text)
        self.assertIn("54 5F  push rsp; pop rdi", text)
        self.assertIn("No equivalent form without it is known.", output("syscall", bad={0x05}))

    def test_program(self):
        text = output("mov rax, 59; mov rdi, rsp; syscall", bad={0, 0x48})
        self.assertIn("mov rdi,rsp  <- 48", text)
        self.assertIn("Bad bytes at 0x0 (48), 0x4 (00), 0x5 (00), 0x6 (00), 0x7 (48)", text)
        self.assertIn("  yours: mov rax, 59  ->  48 C7 C0 3B 00 00 00  (7 bytes, has 00 48)", text)
        self.assertIn("    try: push 59; pop rax  ->  6A 3B 58", text)
        self.assertIn("    try: push rsp; pop rdi  ->  54 5F", text)

    def test_unfixable_listed(self):
        text = output("mov rax, 0x68732f6e69622f; nop", bad={0, 0x48})
        self.assertIn("  yours: mov rax, 0x68732f6e69622f  (no replacement known)", text)


@unittest.skipUnless(platform.system() == "Linux" and platform.machine() == "x86_64",
                     "runs generated code natively")
class Equivalence(unittest.TestCase):
    """Run every suggested form and check it leaves the destination like the original."""

    CASES = ["mov rax, 59", "mov eax, 59", "mov rdi, 0", "xor rax, rax", "sub esi, esi",
             "and rdx, 0", "mov rax, -1", "mov eax, -1", "or rbx, -1", "mov r8, 0x100",
             "mov r12d, 1", "mov rax, 0x68732f6e69622f", "mov eax, 0x10ff",
             "mov rcx, 0x7fffffff", "mov rax, 0x80000000", "mov rdi, -0x80000000",
             "mov rdi, rbx", "mov esi, ebx", "mov r9, r14", "add rbx, 1", "sub ecx, -1",
             "add r10, -1", "sub rcx, 128", "add ax, 128", "cmp eax, 0", "mov eax, 10",
             "mov ebx, 0xff00ff"]
    BAD = [opbytes.NONE, {0}, {0, 0x0A}, {0, 0x48}, {0xFF}, {0, 0xFF, 0xFE}]
    START = ["0x1111111111111111", "0xa2a2a2a2a2a2a2a2", "0x3333333333333333",
             "0xc4c4c4c4c4c4c4c4", None, "0x5555555555555555", "0xe6e6e6e6e6e6e6e6",
             "0x7777777777777777"] + [f"0x{n:x}{n:x}{n:x}{n:x}{n:x}{n:x}{n:x}{n:x}" for n in
                                    range(0x18, 0x98, 0x10)]

    def result(self, folder, name, lines, destination):
        setup = [f"movabs {reg[0]}, {value}" for reg, value in zip(opbytes.GPRS, self.START) if value]
        source = "\n".join([".intel_syntax noprefix", ".text", f".globl {name}", f"{name}:",
                            "push rbx", "push rbp", "push r12", "push r13", "push r14", "push r15",
                            *setup, *lines, f"mov rax, {destination}",
                            "pop r15", "pop r14", "pop r13", "pop r12", "pop rbp", "pop rbx", "ret",
                            ".section .note.GNU-stack,\"\",@progbits", ""])
        obj, lib = Path(folder) / f"{name}.o", Path(folder) / f"{name}.so"
        subprocess.run(["as", "--64", "-o", obj, "-"], input=source, text=True, check=True)
        subprocess.run(["ld", "-shared", "-o", lib, obj], check=True)
        function = getattr(ctypes.CDLL(str(lib)), name)
        function.restype = ctypes.c_uint64
        return function()

    def test_forms_match_original(self):
        with tempfile.TemporaryDirectory() as folder:
            count = 0
            for instruction in self.CASES:
                index = opbytes.REGISTERS[instruction.split()[1].rstrip(",")][0]
                destination = opbytes.GPRS[index][0]
                forms = {}
                for bad in self.BAD:
                    rows = opbytes.alternatives(instruction, 64, bad)
                    forms.update((tuple(lines), None) for lines, data, notes in rows[1:])
                self.assertTrue(forms, instruction)
                expected = self.result(folder, f"f{count}", [instruction], destination)
                for lines in forms:
                    count += 1
                    with self.subTest(instruction=instruction, form="; ".join(lines)):
                        self.assertEqual(self.result(folder, f"f{count}", lines, destination), expected)
                count += 1


if __name__ == "__main__":
    unittest.main()
