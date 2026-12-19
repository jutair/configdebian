from core.process_identity import (
    ProcessIdentityError,
    _get_process_identity,
    _verify_process_identity,
    _validate_identity,
)


class ExecutionContextError(RuntimeError):
    """Raised when an execution context cannot be safely used."""


class ExecutionContext:
    """
    Represents an execution context owned by a specific process.

    The context is bound to the complete process identity:
    PID, process start ticks and system boot ID.

    An inherited context after fork() remains present in the child,
    but cannot be used because its process identity differs.
    """

    def __init__(
        self,
        execution_id,
        operation_id,
        process_identity,
        *,
        _heartbeat_callback=None,
    ):
        if not isinstance(execution_id, str) or not execution_id:
            raise ExecutionContextError("Invalid execution ID.")

        if not isinstance(operation_id, str) or not operation_id:
            raise ExecutionContextError("Invalid operation ID.")

        try:
            _validate_identity(process_identity)
        except ProcessIdentityError as exc:
            raise ExecutionContextError(
                "Invalid owner process identity."
            ) from exc

        if (
            _heartbeat_callback is not None
            and not callable(_heartbeat_callback)
        ):
            raise ExecutionContextError(
                "Invalid heartbeat callback."
            )

        self.execution_id = execution_id
        self.operation_id = operation_id

        # Keep an independent copy to prevent external mutation.
        self._owner_identity = process_identity.copy()

        # Internal callback provided by ExecutionManager.
        self._heartbeat_callback = _heartbeat_callback

    @property
    def process_identity(self):
        """
        Return a copy of the owner process identity.

        External modifications cannot change the stored identity.
        """
        return self._owner_identity.copy()

    def validate_owner(self):
        """
        Validate that the current process is the original owner.

        Raises ExecutionContextError if:
        - The current process cannot be identified.
        - The PID is different.
        - The process start time is different.
        - The system boot ID is different.

        Returns True when ownership is valid.
        """
        try:
            current_identity = _get_process_identity()

            valid = _verify_process_identity(
                self._owner_identity,
                current_identity,
            )

        except ProcessIdentityError as exc:
            raise ExecutionContextError(
                "Unable to validate execution context owner."
            ) from exc

        if not valid:
            raise ExecutionContextError(
                "Execution context does not belong to this process."
            )

        return True

    def heartbeat(self):
        """
        Renew the execution lease.

        Only the process that owns this context can renew its lease.

        Returns the new lease expiration timestamp.
        """
        self.validate_owner()

        if self._heartbeat_callback is None:
            raise ExecutionContextError(
                "Heartbeat is not available for this execution context."
            )

        return self._heartbeat_callback(self)
