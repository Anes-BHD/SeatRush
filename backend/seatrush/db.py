import asyncpg

from . import config


async def create_pool() -> asyncpg.Pool:
    return await asyncpg.create_pool(
        config.DATABASE_URL, min_size=1, max_size=config.DB_POOL_SIZE, command_timeout=10
    )
