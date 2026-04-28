"""
agent/collectors/mysql.py

MySQL status collector using PyMySQL (pure Python — no C extension required).

Design decisions:
  - One connection per collection cycle (not a persistent pool).
    MySQL monitoring runs every 60s; a persistent connection would time out
    between cycles on many server configurations.
  - Credentials come from config, injected via ENV (never hardcoded).
  - Returns a status string alongside data so the backend always knows
    *why* data is missing (offline vs. auth failure vs. unknown error).
  - A dedicated MySQL user with minimal privileges is strongly recommended
    (see SQL comment at the bottom of this file).

Status values returned in result["status"]:
  "online"     — connected and data collected successfully
  "disabled"   — mysql.enabled = false in config; skip silently
  "offline"    — connection refused or MySQL not running
  "auth_error" — wrong user/password
  "error"      — unexpected error (logged with full traceback by caller)
"""

import pymysql
import pymysql.err

from agent.logger import get_logger

log = get_logger(__name__)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def collect_mysql(config: dict) -> dict:
    """
    Collect MySQL server status and per-database sizes.

    Returns a dict that is embedded directly into the metrics payload.
    Never raises — all errors are captured into result["status"] / result["error"].
    """
    mysql_cfg = config.get("mysql", {})

    if not mysql_cfg.get("enabled", True):
        return {"status": "disabled"}

    conn = None
    try:
        conn = _connect(mysql_cfg)
        result = _collect(conn)
        result["status"] = "online"
        result["error"]  = None
        return result

    except pymysql.err.OperationalError as exc:
        error_code = exc.args[0] if exc.args else 0
        # 1045 = Access denied (wrong user/password)
        # 2003 = Can't connect to server (offline / wrong host)
        # 2013 = Lost connection
        if error_code == 1045:
            log.warning("MySQL auth failure", extra={"error_code": error_code})
            return {"status": "auth_error", "error": str(exc)}
        else:
            log.warning("MySQL connection failed", extra={"error_code": error_code})
            return {"status": "offline", "error": str(exc)}

    except Exception as exc:
        log.exception("Unexpected MySQL collection error")
        return {"status": "error", "error": str(exc)}

    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _connect(mysql_cfg: dict):
    """Open a PyMySQL connection. Raises on failure (caller handles)."""
    return pymysql.connect(
        host             = mysql_cfg.get("host", "127.0.0.1"),
        port             = int(mysql_cfg.get("port", 3306)),
        user             = mysql_cfg.get("user", "monitoring"),
        password         = mysql_cfg.get("password", ""),
        connect_timeout  = int(mysql_cfg.get("connect_timeout", 5)),
        cursorclass      = pymysql.cursors.DictCursor,
        # Do not select a default database — we need server-wide status
        database         = None,
    )


def _collect(conn) -> dict:
    """Run status queries and return the data dict (no status/error keys)."""
    result: dict = {}

    with conn.cursor() as cur:
        # --- Global status variables (uptime, connections, slow queries) ---
        cur.execute(
            "SHOW GLOBAL STATUS WHERE Variable_name IN "
            "('Uptime', 'Threads_connected', 'Slow_queries')"
        )
        status_rows = {row["Variable_name"]: row["Value"] for row in cur.fetchall()}

        # --- Max connections setting ---
        cur.execute(
            "SHOW GLOBAL VARIABLES WHERE Variable_name = 'max_connections'"
        )
        var_rows = {row["Variable_name"]: row["Value"] for row in cur.fetchall()}

        result["uptime_seconds"]      = int(status_rows.get("Uptime", 0))
        result["connections_active"]  = int(status_rows.get("Threads_connected", 0))
        result["connections_max"]     = int(var_rows.get("max_connections", 0))
        result["slow_queries"]        = int(status_rows.get("Slow_queries", 0))

        # --- Per-database sizes ---
        # information_schema and performance_schema are internal — skip them
        cur.execute("""
            SELECT
                table_schema                               AS name,
                ROUND(SUM(data_length + index_length) / 1048576, 2) AS size_mb
            FROM information_schema.tables
            WHERE table_schema NOT IN (
                'information_schema', 'performance_schema',
                'mysql', 'sys'
            )
            GROUP BY table_schema
            ORDER BY size_mb DESC
        """)
        result["databases"] = [
            {"name": row["name"], "size_mb": float(row["size_mb"] or 0)}
            for row in cur.fetchall()
        ]

    return result


# ---------------------------------------------------------------------------
# Recommended MySQL user setup (run once on each monitored server):
#
#   CREATE USER 'monitoring'@'127.0.0.1' IDENTIFIED BY 'strong-password';
#   GRANT PROCESS, REPLICATION CLIENT ON *.* TO 'monitoring'@'127.0.0.1';
#   GRANT SELECT ON information_schema.* TO 'monitoring'@'127.0.0.1';
#   FLUSH PRIVILEGES;
#
# This gives the minimum privileges needed:
#   PROCESS          — SHOW GLOBAL STATUS / SHOW GLOBAL VARIABLES
#   REPLICATION CLIENT — future: replication lag monitoring
#   SELECT on information_schema — database size queries
# ---------------------------------------------------------------------------
