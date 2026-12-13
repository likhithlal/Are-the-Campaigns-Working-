"""Allowlisted, parameterized reads of existing SQLite files."""
from contextlib import closing
from pathlib import Path
import sqlite3
from .models import DataError

TABLES = {
    'case_scopes': 'case_scopes.sqlite',
    'ads': 'ads.sqlite',
    'delivery_report': 'delivery_report.sqlite',
    'outcome_reports': 'outcome_reports.sqlite',
    'secondary_reports': 'secondary_reports.sqlite',
    'ad_limits': 'ad_limits.sqlite',
    'ab_tests': 'ab_tests.sqlite',
    'video_segment_metrics': 'video_segment_metrics.sqlite',
}


def connect_readonly(path):
    path = Path(path).resolve()
    if not path.is_file():
        raise DataError(f'Missing existing database {path}')
    connection = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
    connection.execute('PRAGMA query_only=ON')
    connection.row_factory = sqlite3.Row
    return connection


class Database:
    def __init__(self, dataset):
        self.dataset = Path(dataset).resolve()

    def rows(self, table, **filters):
        if table not in TABLES:
            raise DataError(f'Unknown table {table!r}')
        with closing(connect_readonly(self.dataset / TABLES[table])) as connection:
            columns = {row['name'] for row in connection.execute(f'PRAGMA table_info("{table}")')}
            if not columns:
                raise DataError(f'{TABLES[table]} missing table {table}')
            if not set(filters) <= columns:
                raise DataError(f'{table}: unknown filter columns {set(filters) - columns}')
            clauses = [f'"{column}" IS ?' for column in filters]
            sql = f'SELECT * FROM "{table}"'
            if clauses:
                sql += ' WHERE ' + ' AND '.join(clauses)
            return [dict(row) for row in connection.execute(sql, tuple(filters.values()))]

    def schemas(self):
        result = {}
        for table, filename in TABLES.items():
            with closing(connect_readonly(self.dataset / filename)) as connection:
                row = connection.execute(
                    "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
                ).fetchone()
                if row is None:
                    raise DataError(f'{filename}: missing table {table}')
                result[table] = {
                    'path': str(self.dataset / filename),
                    'create_sql': row['sql'],
                    'columns': [dict(r) for r in connection.execute(f'PRAGMA table_info("{table}")')],
                    'foreign_keys': [dict(r) for r in connection.execute(f'PRAGMA foreign_key_list("{table}")')],
                }
        return result
