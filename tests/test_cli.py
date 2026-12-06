"""Black-box tests launch the real CLI in an isolated working directory."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

MAIN = Path(__file__).resolve().parents[1] / "main.py"


class CliTests(unittest.TestCase):
    def test_counter_and_flush_gradebot_sequences_and_restart(self):
        result = self.run_cli(
            "INCR counter\nINCR counter\nDECR counter\nGET counter\n"
            "HSET hash field value\nLPUSH list item\nFLUSHDB\n"
            "GET counter\nEXISTS hash\nEXISTS list\nRANGE a z\nDECR fresh\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "1",
                "2",
                "1",
                "1",
                "1",
                "1",
                "OK",
                "",
                "0",
                "0",
                "END",
                "-1",
            ],
        )
        restored = self.run_cli("GET counter\nGET fresh\n")
        self.assertEqual(restored.returncode, 0, restored.stderr)
        self.assertEqual(restored.stdout, "\n-1\n")

    def test_counter_errors_and_bad_flush_arguments_preserve_data(self):
        result = self.run_cli(
            "SET key text\nINCR key\nDECR key\nINCR\nDECR key extra\n"
            "FLUSHDB extra\nGET key\nSET key 10\nINCR key\nGET key\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(lines[0], "OK")
        self.assertTrue(all(line.startswith("ERROR:") for line in lines[1:6]))
        self.assertEqual(lines[6:], ["text", "OK", "11", "11"])

    def test_flush_and_counter_transaction_cli(self):
        result = self.run_cli(
            "SET key 10\nBEGIN\nINCR key\nFLUSHDB\nGET key\nABORT\nGET key\n"
            "BEGIN\nFLUSHDB\nDECR fresh\nCOMMIT\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "OK",
                "OK",
                "11",
                "OK",
                "",
                "OK",
                "10",
                "OK",
                "OK",
                "-1",
                "OK",
            ],
        )
        restored = self.run_cli('GET key\nGET fresh\nRANGE "" ""\n')
        self.assertEqual(restored.returncode, 0, restored.stderr)
        self.assertEqual(restored.stdout.splitlines(), ["", "-1", "fresh", "END"])

    def test_hash_and_list_gradebot_sequences(self):
        result = self.run_cli(
            "HSET hash field1 hashval1\nHSET hash field2 hashval2\n"
            "HGET hash field1\nHGETALL hash\nLPUSH list item1\n"
            "RPUSH list item2\nLPUSH list item3\nLRANGE list 0 -1\nLPOP list\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "1",
                "1",
                "hashval1",
                "field1",
                "hashval1",
                "field2",
                "hashval2",
                "1",
                "2",
                "3",
                "item3",
                "item1",
                "item2",
                "item3",
            ],
        )
        restarted = self.run_cli("HGET hash field2\nLRANGE list 0 -1\n")
        self.assertEqual(restarted.returncode, 0, restarted.stderr)
        self.assertEqual(restarted.stdout.splitlines(), ["hashval2", "item1", "item2"])

    def test_collection_errors_continue_and_empty_reads_respond(self):
        result = self.run_cli(
            "HSET hash field value\nGET hash\nMGET absent hash\n"
            "RPUSH hash wrong\nHSET hash\nHGET hash\nHGETALL\nLPUSH list\n"
            "RPUSH\nLRANGE list a b\nLRANGE list 0\nLPOP\n"
            "HGET absent field\nHGETALL absent\nLRANGE absent 0 -1\nLPOP absent\n"
            "HGET hash field\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(lines[0], "1")
        self.assertTrue(all(line.startswith("ERROR:") for line in lines[1:12]))
        self.assertEqual(lines[12:], ["", "", "", "", "value"])

    def test_killed_process_only_recovers_committed_writes(self):
        for commit in (False, True):
            with self.subTest(commit=commit):
                with subprocess.Popen(
                    [sys.executable, str(MAIN)],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    cwd=self.directory,
                ) as process:
                    try:
                        commands = "BEGIN\nSET killed value\n"
                        if commit:
                            commands += "COMMIT\n"
                        # GET is a barrier: seeing its response proves all prior
                        # commands (including fsync on COMMIT) have completed.
                        commands += "GET killed\n"
                        process.stdin.write(commands)
                        process.stdin.flush()
                        import concurrent.futures

                        with concurrent.futures.ThreadPoolExecutor() as executor:
                            response = executor.submit(
                                lambda: [
                                    process.stdout.readline()
                                    for _ in range(4 if commit else 3)
                                ]
                            )
                            try:
                                lines = response.result(timeout=10)
                            finally:
                                process.kill()
                                process.wait(timeout=10)
                        self.assertEqual(lines[-1], "value\n")
                    finally:
                        if process.poll() is None:
                            process.kill()
                            process.wait(timeout=10)
                restored = self.run_cli("GET killed\n")
                self.assertEqual(restored.returncode, 0, restored.stderr)
                self.assertEqual(restored.stdout, "value\n" if commit else "\n")

    def test_transactions_abort_and_commit_across_processes(self):
        result = self.run_cli(
            "BEGIN\nSET key aborted\nGET key\nABORT\nGET key\n"
            "BEGIN\nSET key committed\nCOMMIT\nGET key\nEXIT\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "OK",
                "OK",
                "aborted",
                "OK",
                "",
                "OK",
                "OK",
                "OK",
                "committed",
            ],
        )
        restarted = self.run_cli("GET key\n")
        self.assertEqual(restarted.returncode, 0, restarted.stderr)
        self.assertEqual(restarted.stdout, "committed\n")

    def test_uncommitted_changes_are_discarded_on_exit_or_eof(self):
        for ending in ("EXIT\n", ""):
            with self.subTest(ending=ending):
                result = self.run_cli("BEGIN\nSET pending value\n" + ending)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((self.directory / "data.db").read_bytes(), b"")
                self.assertEqual(self.run_cli("GET pending\n").stdout, "\n")

    def test_transaction_errors_preserve_active_transaction(self):
        result = self.run_cli(
            "COMMIT\nABORT\nBEGIN extra\nBEGIN\nSET key value\n"
            "BEGIN\nCOMMIT extra\nABORT extra\nGET key\nCOMMIT\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertTrue(all(lines[i].startswith("ERROR:") for i in (0, 1, 2, 5, 6, 7)))
        self.assertEqual(lines[8:], ["value", "OK"])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def run_cli(self, commands):
        return subprocess.run(
            [sys.executable, str(MAIN)],
            input=commands,
            text=True,
            capture_output=True,
            cwd=self.directory,
            timeout=10,
        )

    def test_set_get_overwrite_and_missing(self):
        result = self.run_cli(
            "SET name Ada\nGET name\nSET name Grace\nGET name\nGET missing\nEXIT\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["OK", "Ada", "OK", "Grace", ""])
        self.assertEqual(result.stderr, "")

    def test_separate_process_restores_values_after_eof(self):
        first = self.run_cli("SET greeting hello world\n")
        self.assertEqual(first.returncode, 0, first.stderr)
        second = self.run_cli("GET greeting\nEXIT\n")
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(second.stdout, "hello world\n")

    def test_exit_stops_processing(self):
        result = self.run_cli("EXIT\nSET ignored value\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual((self.directory / "data.db").read_bytes(), b"")

    def test_invalid_commands_do_not_stop_loop_or_write(self):
        result = self.run_cli(
            "\nSET key\nGET\nGET key extra\nEXIT extra\nUNKNOWN\nGET key\nEXIT\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), 6)
        self.assertTrue(all(line.startswith("ERROR:") for line in lines[:5]))
        self.assertEqual(lines[-1], "")
        self.assertEqual((self.directory / "data.db").read_bytes(), b"")

    def test_commands_are_case_insensitive_and_keys_are_case_sensitive(self):
        result = self.run_cli("set Name Ada\nget Name\nget name\nexit\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["OK", "Ada", ""])

    def test_missing_get_emits_one_empty_response_per_command(self):
        result = self.run_cli("GET absent\nGET another\nEXIT\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        # Gradebot's NonexistentGet rejects trimmed lines longer than two
        # characters; later missing-value checks accept an empty response.
        self.assertEqual(result.stdout, "\n\n")
        self.assertEqual(result.stderr, "")

    def test_corrupt_log_fails_without_modifying_it(self):
        path = self.directory / "data.db"
        path.write_bytes(b"broken\n")
        result = self.run_cli("SET name Ada\n")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn("Invalid record at line 1", result.stderr)
        self.assertEqual(path.read_bytes(), b"broken\n")

    def test_delete_exists_and_restart(self):
        result = self.run_cli(
            "SET key value\nEXISTS key\nDEL key\nEXISTS key\nGET key\nDEL key\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["OK", "1", "1", "0", "", "0"])
        restarted = self.run_cli("GET key\nEXISTS key\nSET key restored\nGET key\n")
        self.assertEqual(restarted.returncode, 0, restarted.stderr)
        self.assertEqual(restarted.stdout.splitlines(), ["", "0", "OK", "restored"])

    def test_multi_operations_preserve_order_and_duplicate_keys(self):
        first = self.run_cli("MSET a first b second a latest\nMGET b a absent a\n")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(
            first.stdout.splitlines(), ["OK", "second", "latest", "", "latest"]
        )
        restarted = self.run_cli("MGET a b\n")
        self.assertEqual(restarted.returncode, 0, restarted.stderr)
        self.assertEqual(restarted.stdout.splitlines(), ["latest", "second"])

    def test_range_matches_gradebot_bounds_and_terminator(self):
        result = self.run_cli(
            'MSET e 5 c 3 a 1 d 4 b 2\nRANGE b d\nRANGE "" c\n'
            'RANGE d ""\nRANGE z a\nDEL c\nRANGE b d\n'
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "OK",
                "b",
                "c",
                "d",
                "END",
                "a",
                "b",
                "c",
                "END",
                "d",
                "e",
                "END",
                "END",
                "1",
                "b",
                "d",
                "END",
            ],
        )

    def test_invalid_multi_commands_do_not_partially_write(self):
        result = self.run_cli(
            "MSET a 1 unpaired\nMSET\nMGET\nDEL\nEXISTS a extra\nRANGE a\nGET a\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout.splitlines()), 7)
        self.assertTrue(
            all(line.startswith("ERROR:") for line in result.stdout.splitlines()[:6])
        )
        self.assertEqual(result.stdout.splitlines()[-1], "")
        self.assertEqual((self.directory / "data.db").read_bytes(), b"")

    def test_expiration_commands_and_invalid_arguments(self):
        result = self.run_cli(
            "TTL absent\nEXPIRE absent 5\nSET key value\nTTL key\n"
            "EXPIRE key 100\nEXPIRE key nope\nEXPIRE key 1.5\n"
            "EXPIRE key\nTTL\nTTL key extra\nGET key\nEXPIRE key 0\n"
            "TTL key\nGET key\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(lines[:5], ["-2", "0", "OK", "-1", "1"])
        self.assertTrue(all(line.startswith("ERROR:") for line in lines[5:10]))
        self.assertEqual(lines[10:], ["value", "1", "-2", ""])
