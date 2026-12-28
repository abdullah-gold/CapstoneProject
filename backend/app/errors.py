class ApiError(Exception):
    """A problem the client should see. `detail` is always a plain string."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail
