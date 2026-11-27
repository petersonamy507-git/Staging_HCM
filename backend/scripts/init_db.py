"""Create the InovioHCM database and a least-privilege application account.

Run once per MySQL server. Admin credentials are read from the environment and never stored:

    $env:MYSQL_ADMIN_USER = "root"
    $env:MYSQL_ADMIN_PASSWORD = "..."
    python scripts/init_db.py

The script never drops or recreates anything. It only runs CREATE ... IF NOT EXISTS and GRANT.
"""

import os
import re
import sys
from pathlib import Path

import pymysql

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402

IDENT = re.compile(r"^[A-Za-z0-9_]+$")


def main() -> int:
    settings = get_settings()
    admin_user = os.environ.get("MYSQL_ADMIN_USER", "root")
    admin_password = os.environ.get("MYSQL_ADMIN_PASSWORD")
    if admin_password is None:
        print("Set MYSQL_ADMIN_PASSWORD (and optionally MYSQL_ADMIN_USER) first.")
        return 2
    if not IDENT.match(settings.db_name) or not IDENT.match(settings.db_user):
        print("DB_NAME and DB_USER may only contain letters, digits, and underscores.")
        return 2
    if not settings.db_password:
        print("DB_PASSWORD is empty in backend/.env.")
        return 2

    conn = pymysql.connect(host=settings.db_host, port=settings.db_port, user=admin_user, password=admin_password, connect_timeout=10)
    try:
        with conn.cursor() as cur:
            cur.execute("SHOW DATABASES LIKE %s", (settings.db_name,))
            existed = cur.fetchone() is not None
            cur.execute(
                f"CREATE DATABASE IF NOT EXISTS `{settings.db_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
            print(f"database {settings.db_name}: {'already existed, left unchanged' if existed else 'created'}")
            for host in ("localhost", "127.0.0.1"):
                cur.execute(f"CREATE USER IF NOT EXISTS '{settings.db_user}'@'{host}' IDENTIFIED BY %s", (settings.db_password,))
                cur.execute(f"GRANT ALL PRIVILEGES ON `{settings.db_name}`.* TO '{settings.db_user}'@'{host}'")
            cur.execute("FLUSH PRIVILEGES")
            print(f"account {settings.db_user}: limited to {settings.db_name}.*")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
