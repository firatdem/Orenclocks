class Problem(Exception):
    """A public, safe-to-display API error."""

    def __init__(self, status, code, message, *, choices=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.choices = choices

    @property
    def body(self):
        body = {"error": self.code, "message": self.message}
        if self.choices:
            body["choices"] = self.choices
        return body
