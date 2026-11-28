import os
import tempfile
import unittest

from rocketcopy.engine import CopyOptions, RobocopyRun, build_args, describe_exit_code, parse_file_tokens
from rocketcopy.scan import scan_tree


def make_tree(root, n_dirs=5, n_files=20, size=1000):
    for d in range(n_dirs):
        sub = os.path.join(root, f"dir{d}", "nested")
        os.makedirs(sub)
        for i in range(n_files):
            with open(os.path.join(sub, f"f{i}.bin"), "wb") as f:
                f.write(os.urandom(size + i))


class ArgsTests(unittest.TestCase):
    def test_modes_and_threads(self):
        with tempfile.TemporaryDirectory() as src:
            a = build_args(CopyOptions(src, src + "_out", threads=1))
            self.assertIn("/E", a)
            self.assertFalse(any(x.startswith("/MT") for x in a))
            a = build_args(CopyOptions(src, src + "_out", threads=32, mode="update"))
            self.assertIn("/XO", a)
            self.assertIn("/MT:32", a)
            a = build_args(CopyOptions(src, src + "_out", mode="mirror", exclude_dirs=["node_modules"]))
            self.assertIn("/MIR", a)
            self.assertEqual(a[a.index("/XD") + 1], "node_modules")

    def test_drive_root_has_no_trailing_backslash(self):
        a = build_args(CopyOptions("D:\\", "G:\\x"))
        self.assertFalse(a[1].endswith("\\"))

    def test_rejects_dest_inside_source(self):
        with tempfile.TemporaryDirectory() as src:
            with self.assertRaises(ValueError):
                CopyOptions(src, os.path.join(src, "inner")).validate()

    def test_parse_line(self):
        self.assertEqual(
            parse_file_tokens("\t    New File  \t\t   25113\tD:\\a b\\c.opus"),
            [("New File", 25113, "D:\\a b\\c.opus")])
        self.assertEqual(parse_file_tokens("   Files :  10  10  0  0  0  0"), [])
        self.assertEqual(parse_file_tokens("  Options : *.* /V /FP /MT:64 /R:1 "), [])

    def test_parse_interleaved_mt_lines(self):
        # Real /MT log lines where entries from different threads interleave.
        line = ("C:\\t\\src\\f1.bin\t          same\t\t     124\tC:\\t\\src\\f24.bin")
        self.assertEqual([t[:2] for t in parse_file_tokens(line)], [("same", 124)])
        self.assertEqual(parse_file_tokens("\t          same\t\t     123\t"), [("same", 123, "")])
        self.assertEqual(parse_file_tokens("C:\\t\\src\\f0.binC:\\t\\src\\f9.bin"), [])

    def test_exit_codes(self):
        self.assertIn("copied", describe_exit_code(3))
        self.assertIn("could not", describe_exit_code(9))


class RunTests(unittest.TestCase):
    def test_copy_then_resync(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = os.path.join(tmp, "src"), os.path.join(tmp, "dst")
            make_tree(src)
            total = scan_tree(src)
            self.assertEqual(total.files, 100)

            run = RobocopyRun(CopyOptions(src, dst, threads=8))
            run.start()
            code = run.wait()
            st = run.snapshot()
            self.assertEqual(code, 1)
            self.assertEqual(st.copied_files, 100)
            self.assertEqual(st.processed_bytes, total.bytes)
            self.assertEqual(st.summary["files"][:2], [100, 100])
            self.assertEqual(scan_tree(dst).bytes, total.bytes)

            run = RobocopyRun(CopyOptions(src, dst, threads=8))
            run.start()
            self.assertEqual(run.wait(), 0)
            st = run.snapshot()
            self.assertEqual(st.copied_files, 0)
            self.assertEqual(st.skipped_files, 100)  # progress still reaches 100%

    def test_unicode_names_and_many_threads(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = os.path.join(tmp, "src"), os.path.join(tmp, "dst")
            make_tree(src, n_dirs=20, n_files=50, size=100)
            names = ["résumé.txt", "日本語.txt", "हिन्दी.txt"]
            for n in names:
                with open(os.path.join(src, n), "w", encoding="utf-8") as f:
                    f.write(n)
            for _ in range(2):  # fresh copy, then a no-change re-run
                run = RobocopyRun(CopyOptions(src, dst, threads=64))
                run.start()
                self.assertLess(run.wait(), 8)
                st = run.snapshot()
                self.assertEqual(st.processed_files, 1003)
            self.assertEqual(st.skipped_files, 1003)
            run = RobocopyRun(CopyOptions(src, os.path.join(tmp, "dst2")))
            run.start()
            run.wait()
            for n in names:
                self.assertTrue(os.path.exists(os.path.join(tmp, "dst2", n)))

    def test_mirror_reports_extras(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = os.path.join(tmp, "src"), os.path.join(tmp, "dst")
            make_tree(src, n_dirs=1, n_files=3)
            os.makedirs(dst)
            open(os.path.join(dst, "stale.txt"), "w").close()
            run = RobocopyRun(CopyOptions(src, dst, mode="mirror"))
            run.start()
            self.assertLess(run.wait(), 8)
            self.assertEqual(run.snapshot().extra_files, 1)
            self.assertFalse(os.path.exists(os.path.join(dst, "stale.txt")))


if __name__ == "__main__":
    unittest.main()
