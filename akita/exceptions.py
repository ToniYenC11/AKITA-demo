class IngestError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


class IndexMismatchError(Exception):
    """Index was built with a different embedder."""
