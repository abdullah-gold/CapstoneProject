import os
import tempfile

from app import db
from app.accounts import register


class DbCase:
    """Mixin: a fresh sqlite file for every test."""

    def setUp(self) -> None:
        self._dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self._dir.name, "test.db")
        db.init(self.path)
        self.conn = db.connect(self.path)

    def tearDown(self) -> None:
        self.conn.close()
        self._dir.cleanup()

    def user(self, name: str = "Test User", email: str = "a@example.com") -> dict:
        return register(self.conn, name, email, "longenough1")
