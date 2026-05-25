from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from .config import DatabaseConfig
from .models import Base


class Database:
    def __init__(self, config: DatabaseConfig):
        self.config = config
        self.engine = create_async_engine(
            config.url,
            pool_size=config.pool_size,
            max_overflow=config.max_overflow,
            echo=False,
        )
        self.session_factory = async_sessionmaker(
            self.engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

    async def create_tables(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS \"uuid-ossp\""))

    async def drop_tables(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)

    @asynccontextmanager
    async def session(self) -> AsyncGenerator[AsyncSession, None]:
        async with self.session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    @asynccontextmanager
    async def session_with_tenant(
        self,
        tenant_id: str,
    ) -> AsyncGenerator[AsyncSession, None]:
        async with self.session_factory() as session:
            await session.execute(
                text(f"SET LOCAL app.current_tenant_id = '{tenant_id}'")
            )
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    async def apply_rls_policies(self) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(text("""
                CREATE OR REPLACE FUNCTION set_current_tenant()
                RETURNS void AS $$
                BEGIN
                    IF current_setting('app.current_tenant_id', true) IS NOT NULL THEN
                        PERFORM set_config('app.current_tenant_id', current_setting('app.current_tenant_id', true), true);
                    END IF;
                END;
                $$ LANGUAGE plpgsql;
            """))

            await conn.execute(text("""
                CREATE OR REPLACE FUNCTION enforce_tenantisolation()
                RETURNS trigger AS $$
                BEGIN
                    IF current_setting('app.current_tenant_id', true) IS NOT NULL THEN
                        IF NEW.tenant_id::text != current_setting('app.current_tenant_id', true) THEN
                            RAISE EXCEPTION 'Tenant isolation violation';
                        END IF;
                    END IF;
                    RETURN NEW;
                END;
                $$ LANGUAGE plpgsql;
            """))

            tables = ['api_keys', 'mcp_servers', 'tools', 'sessions', 'tool_calls', 'audit_logs', 'tool_transitions']
            for table in tables:
                await conn.execute(text(f"""
                    DROP POLICY IF EXISTS tenant_isolation_{table} ON {table};
                    CREATE POLICY tenant_isolation_{table} ON {table}
                    FOR ALL
                    USING (tenant_id::text = current_setting('app.current_tenant_id', true));
                """))

    async def close(self) -> None:
        await self.engine.dispose()
