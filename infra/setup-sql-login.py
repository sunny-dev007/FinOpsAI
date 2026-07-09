#!/usr/bin/env python3
"""Create dedicated SQL login for FinOps app (when AAD-only blocks MI ODBC on Linux)."""
from __future__ import annotations

import secrets
import struct
import string
import sys

import pyodbc
from azure.identity import AzureCliCredential

SERVER = "hive-inteldb.database.windows.net"
DATABASE = "hive_docIntel_DB"
SCHEMA = "azscan"
LOGIN = "finops_app"
SQL_COPT_SS_ACCESS_TOKEN = 1256


def _password() -> str:
    alphabet = string.ascii_letters + string.digits + "!@#$%"
    return "".join(secrets.choice(alphabet) for _ in range(24))


def main() -> int:
    password = _password()
    credential = AzureCliCredential()
    token = credential.get_token("https://database.windows.net/.default").token
    token_bytes = token.encode("utf-16-le")
    token_struct = struct.pack(f"<I{len(token_bytes)}s", len(token_bytes), token_bytes)
    conn_str = (
        "DRIVER={ODBC Driver 18 for SQL Server};"
        f"SERVER={SERVER};DATABASE=master;Encrypt=yes;TrustServerCertificate=no;"
    )
    master = pyodbc.connect(conn_str, attrs_before={SQL_COPT_SS_ACCESS_TOKEN: token_struct})
    master.autocommit = True
    cur = master.cursor()
    safe_pw = password.replace("'", "''")
    cur.execute(
        f"IF NOT EXISTS (SELECT 1 FROM sys.sql_logins WHERE name = N'{LOGIN}') "
        f"CREATE LOGIN [{LOGIN}] WITH PASSWORD = N'{safe_pw}'"
    )
    print(f"OK: login [{LOGIN}]")

    db_conn_str = (
        "DRIVER={ODBC Driver 18 for SQL Server};"
        f"SERVER={SERVER};DATABASE={DATABASE};Encrypt=yes;TrustServerCertificate=no;"
    )
    db = pyodbc.connect(db_conn_str, attrs_before={SQL_COPT_SS_ACCESS_TOKEN: token_struct})
    db.autocommit = True
    dcur = db.cursor()
    stmts = [
        f"IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE name = N'{LOGIN}') "
        f"CREATE USER [{LOGIN}] FOR LOGIN [{LOGIN}]",
        f"IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = N'{SCHEMA}') "
        f"EXEC(N'CREATE SCHEMA [{SCHEMA}]')",
        f"ALTER ROLE db_datareader ADD MEMBER [{LOGIN}]",
        f"ALTER ROLE db_datawriter ADD MEMBER [{LOGIN}]",
        f"ALTER ROLE db_ddladmin ADD MEMBER [{LOGIN}]",
        f"GRANT CONTROL ON SCHEMA::{SCHEMA} TO [{LOGIN}]",
    ]
    for sql in stmts:
        try:
            dcur.execute(sql)
            print(f"OK: {sql[:70]}...")
        except pyodbc.Error as exc:
            if "already" in str(exc).lower() or "member" in str(exc).lower():
                print(f"SKIP: {exc}")
            else:
                raise
    print(f"FINOPS_SQL_USER={LOGIN}")
    print(f"FINOPS_SQL_PASSWORD={password}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
