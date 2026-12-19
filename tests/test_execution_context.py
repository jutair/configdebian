import os
import unittest
from unittest.mock import patch

from core.process_identity import _get_process_identity
from core.execution_context import (
    ExecutionContext,
    ExecutionContextError,
)


class TestExecutionContext(unittest.TestCase):

    def setUp(self):
        self.identity = _get_process_identity()

        self.context = ExecutionContext(
            execution_id="11111111-1111-4111-8111-111111111111",
            operation_id="22222222-2222-4222-8222-222222222222",
            process_identity=self.identity,
        )

    def test_ec001_owner_process_can_use_context(self):
        self.assertTrue(self.context.validate_owner())

    def test_ec002_different_process_cannot_use_context(self):
        other_identity = self.identity.copy()
        other_identity["pid"] += 1

        with patch(
            "core.execution_context._get_process_identity",
            return_value=other_identity,
        ):
            with self.assertRaises(ExecutionContextError):
                self.context.validate_owner()

    @unittest.skipUnless(
        hasattr(os, "fork"),
        "Requires fork support",
    )
    def test_ec003_child_cannot_use_inherited_context(self):
        read_fd, write_fd = os.pipe()

        try:
            pid = os.fork()
        except BaseException:
            os.close(read_fd)
            os.close(write_fd)
            raise

        if pid == 0:
            try:
                os.close(read_fd)

                try:
                    self.context.validate_owner()
                    result = "UNEXPECTED_SUCCESS"

                except ExecutionContextError:
                    result = "REJECTED"

                os.write(write_fd, result.encode())

            finally:
                os.close(write_fd)
                os._exit(0)

        os.close(write_fd)

        try:
            result = os.read(read_fd, 128).decode()
            _, status = os.waitpid(pid, 0)

        finally:
            os.close(read_fd)

        self.assertEqual(os.waitstatus_to_exitcode(status), 0)
        self.assertEqual(result, "REJECTED")

        # The parent must remain the valid owner.
        self.assertTrue(self.context.validate_owner())

    def test_ec004_reused_pid_is_rejected(self):
        different_identity = self.identity.copy()
        different_identity["process_start_ticks"] += 100

        with patch(
            "core.execution_context._get_process_identity",
            return_value=different_identity,
        ):
            with self.assertRaises(ExecutionContextError):
                self.context.validate_owner()

    def test_ec005_external_identity_modification_does_not_change_owner(self):
        exposed_identity = self.context.process_identity

        exposed_identity["pid"] += 100
        exposed_identity["process_start_ticks"] += 100

        self.assertTrue(self.context.validate_owner())

    def test_ec006_empty_execution_id_is_rejected(self):
        with self.assertRaises(ExecutionContextError):
            ExecutionContext(
                execution_id="",
                operation_id="22222222-2222-4222-8222-222222222222",
                process_identity=self.identity,
            )

    def test_ec007_empty_operation_id_is_rejected(self):
        with self.assertRaises(ExecutionContextError):
            ExecutionContext(
                execution_id="11111111-1111-4111-8111-111111111111",
                operation_id="",
                process_identity=self.identity,
            )

    def test_ec008_incomplete_process_identity_is_rejected(self):
        invalid_identity = {
            "pid": self.identity["pid"],
            "process_start_ticks": self.identity["process_start_ticks"],
        }

        with self.assertRaises(ExecutionContextError):
            ExecutionContext(
                execution_id="11111111-1111-4111-8111-111111111111",
                operation_id="22222222-2222-4222-8222-222222222222",
                process_identity=invalid_identity,
            )


if __name__ == "__main__":
    unittest.main()
