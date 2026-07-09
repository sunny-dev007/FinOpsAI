#!/usr/bin/env python3
"""Grant finops0 managed identity access to hive_docIntel_DB (azscan schema)."""
from __future__ import annotations

import struct
import sys

import pyodbc
from azure.identity import AzureCliCredential

SERVER = "hive-inteldb.database.windows.net"
DATABASE = "hive_docIntel_DB"
SCHEMA = "azscan"
MI_NAME = "finops0"

SQL_COPT_SS_ACCESS_TOKEN = 1256


def main() -> int:
    credential = AzureCliCredential()
    token = credential.get_token("https://database.windows.net/.default").token
    token_bytes = token.encode("utf-16-le")
    token_struct = struct.pack(f"<I{len(token_bytes)}s", len(token_bytes), token_bytes)

    conn_str = (
        "DRIVER={ODBC Driver 18 for SQL Server};"
        f"SERVER={SERVER};DATABASE={DATABASE};Encrypt=yes;TrustServerCertificate=no;"
    )
    conn = pyodbc.connect(conn_str, attrs_before={SQL_COPT_SS_ACCESS_TOKEN: token_struct})
    conn.autocommit = True
    cur = conn.cursor()

    statements = [
        f"IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = N'{SCHEMA}') "
        f"EXEC(N'CREATE SCHEMA [{SCHEMA}]')",
        f"IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE name = N'{MI_NAME}') "
        f"CREATE USER [{MI_NAME}] FROM EXTERNAL PROVIDER",
        f"ALTER ROLE db_datareader ADD MEMBER [{MI_NAME}]",
        f"ALTER ROLE db_datawriter ADD MEMBER [{MI_NAME}]",
        f"ALTER ROLE db_ddladmin ADD MEMBER [{MI_NAME}]",
        f"GRANT CONTROL ON SCHEMA::{SCHEMA} TO [{MI_NAME}]",
    ]
    for sql in statements:
        try:
            cur.execute(sql)
            print(f"OK: {sql[:70]}...")
        except pyodbc.Error as exc:
            if "already a member" in str(exc).lower() or "already exists" in str(exc).lower():
                print(f"SKIP: {exc}")
            else:
                raise
    print(f"SQL MI user [{MI_NAME}] ready on {DATABASE}.{SCHEMA}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
