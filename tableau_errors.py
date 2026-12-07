"""The CLI's error type and exit codes, in a module of their own so that importing them costs nothing."""

EXIT_FAILED, EXIT_USAGE, EXIT_REFUSED = 1, 2, 3


class CliError(Exception):
    """A problem to report on stderr; exit_code says which kind."""

    def __init__(self, message, exit_code=EXIT_USAGE):
        super().__init__(message)
        self.exit_code = exit_code
