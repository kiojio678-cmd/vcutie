"""Buffered DB-API cursor shared by the local validity adapter."""

class ResultCursor:
    """Buffered DB-API result; lastrowid survives later statements and close()."""
    def __init__(self, rows=(), description=None, rowcount=-1, lastrowid=None):
        self._rows = list(rows or ())
        self._position = 0
        self.description = description
        self.rowcount = rowcount
        self.lastrowid = lastrowid
        self.arraysize = 1

    @classmethod
    def capture(cls, cursor):
        description = cursor.description
        rowcount, lastrowid = cursor.rowcount, cursor.lastrowid
        try:
            rows = cursor.fetchall() if description else []
            return cls(rows, description, rowcount, lastrowid)
        finally:
            cursor.close()

    def fetchone(self):
        if self._position >= len(self._rows):
            return None
        row = self._rows[self._position]
        self._position += 1
        return row

    def fetchmany(self, size=None):
        size = self.arraysize if size is None else size
        if size < 0:
            return self.fetchall()
        end = min(len(self._rows), self._position + size)
        result = self._rows[self._position:end]
        self._position = end
        return result

    def fetchall(self):
        result = self._rows[self._position:]
        self._position = len(self._rows)
        return result

    def close(self):
        self._rows = []
        self._position = 0

    def __iter__(self):
        return self

    def __next__(self):
        row = self.fetchone()
        if row is None:
            raise StopIteration
        return row
