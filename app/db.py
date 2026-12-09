from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool


async def open_pool(dsn: str) -> AsyncConnectionPool:
    pool = AsyncConnectionPool(dsn, open=False, kwargs={"autocommit": True}, min_size=1, max_size=10)
    await pool.open()
    sql = (Path(__file__).resolve().parent.parent / "sql" / "init.sql").read_text()
    async with pool.connection() as conn:
        await conn.execute(sql)
    return pool


async def create_run(pool, run_id: str, task: str, user: str):
    async with pool.connection() as c:
        await c.execute("INSERT INTO runs(run_id, task, created_by, status) VALUES (%s,%s,%s,'running')",
                        (run_id, task, user))


async def set_status(pool, run_id: str, status: str, error: str | None = None):
    async with pool.connection() as c:
        await c.execute("UPDATE runs SET status=%s, error=%s, updated_at=now() WHERE run_id=%s",
                        (status, error, run_id))


async def claim_for_resume(pool, run_id: str) -> bool:
    """Atomically flip awaiting_approval -> running so a decision can only be applied once."""
    async with pool.connection() as c:
        cur = await c.execute(
            "UPDATE runs SET status='running', updated_at=now() "
            "WHERE run_id=%s AND status='awaiting_approval' RETURNING run_id", (run_id,))
        return await cur.fetchone() is not None


async def get_run(pool, run_id: str) -> dict | None:
    async with pool.connection() as c:
        cur = c.cursor(row_factory=dict_row)
        await cur.execute("SELECT * FROM runs WHERE run_id=%s", (run_id,))
        return await cur.fetchone()


async def list_runs(pool, status: str | None = None) -> list[dict]:
    async with pool.connection() as c:
        cur = c.cursor(row_factory=dict_row)
        if status:
            await cur.execute("SELECT * FROM runs WHERE status=%s ORDER BY created_at DESC LIMIT 100", (status,))
        else:
            await cur.execute("SELECT * FROM runs ORDER BY created_at DESC LIMIT 100")
        return await cur.fetchall()
