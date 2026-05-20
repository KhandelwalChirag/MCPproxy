"""initial schema with RLS

Revision ID: 001_initial
Revises:
Create Date: 2026-04-26

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '001_initial'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute('CREATE EXTENSION IF NOT EXISTS "uuid-ossp"')

    op.execute("""
        DO $$ BEGIN
            CREATE TYPE tenantplan AS ENUM ('starter', 'growth', 'scale', 'enterprise');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE transporttype AS ENUM ('stdio', 'sse', 'http');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE taskphase AS ENUM ('exploration', 'execution', 'verification', 'integration');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE tooldomain AS ENUM (
                'filesystem', 'version_control', 'code_execution', 'testing',
                'database', 'package_manager', 'ci_cd', 'messaging',
                'email', 'calendar', 'infrastructure', 'documentation'
            );
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)

    op.create_table(
        'tenants',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('uuid_generate_v4()')),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('plan', postgresql.ENUM('starter', 'growth', 'scale', 'enterprise', name='tenantplan', create_type=False), default='starter'),
        sa.Column('max_servers', sa.Integer, default=3),
        sa.Column('max_sessions_per_day', sa.Integer, default=500),
        sa.Column('max_tool_calls_per_day', sa.Integer, default=5000),
        sa.Column('max_api_requests_per_min', sa.Integer, default=60),
        sa.Column('custom_signal_weights', postgresql.JSONB, nullable=True),
        sa.Column('custom_taxonomy_rules', postgresql.JSONB, nullable=True),
        sa.Column('created_at', sa.DateTime, server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime, server_default=sa.text('now()'), onupdate=sa.text('now()')),
    )

    op.create_table(
        'api_keys',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('uuid_generate_v4()')),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('tenants.id', ondelete='CASCADE'), nullable=False),
        sa.Column('key_hash', sa.String(64), nullable=False, unique=True),
        sa.Column('prefix', sa.String(32), nullable=False),
        sa.Column('name', sa.String(255), nullable=True),
        sa.Column('is_admin', sa.Boolean, default=False),
        sa.Column('last_used_at', sa.DateTime, nullable=True),
        sa.Column('created_at', sa.DateTime, server_default=sa.text('now()')),
    )
    op.create_index('ix_api_keys_key_hash', 'api_keys', ['key_hash'])
    op.create_index('ix_api_keys_tenant_id', 'api_keys', ['tenant_id'])

    op.create_table(
        'mcp_servers',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('uuid_generate_v4()')),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('tenants.id', ondelete='CASCADE'), nullable=False),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('transport_type', postgresql.ENUM('stdio', 'sse', 'http', name='transporttype', create_type=False), nullable=False),
        sa.Column('command', sa.String(1024), nullable=True),
        sa.Column('args', postgresql.JSON, nullable=True),
        sa.Column('env', postgresql.JSON, nullable=True),
        sa.Column('url', sa.String(1024), nullable=True),
        sa.Column('enabled', sa.Boolean, default=True),
        sa.Column('health_status', sa.String(32), default='unknown'),
        sa.Column('last_health_check', sa.DateTime, nullable=True),
        sa.Column('last_sync_at', sa.DateTime, nullable=True),
        sa.Column('tool_count', sa.Integer, default=0),
        sa.Column('created_at', sa.DateTime, server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime, server_default=sa.text('now()'), onupdate=sa.text('now()')),
        sa.UniqueConstraint('name', 'tenant_id', name='ix_mcp_servers_name_tenant'),
    )
    op.create_index('ix_mcp_servers_tenant_id', 'mcp_servers', ['tenant_id'])

    op.create_table(
        'tools',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('uuid_generate_v4()')),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('tenants.id', ondelete='CASCADE'), nullable=False),
        sa.Column('server_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('mcp_servers.id', ondelete='CASCADE'), nullable=False),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('description', sa.Text, nullable=True),
        sa.Column('input_schema', postgresql.JSON, nullable=True),
        sa.Column('domain', postgresql.ENUM('filesystem', 'version_control', 'code_execution', 'testing', 'database', 'package_manager', 'ci_cd', 'messaging', 'email', 'calendar', 'infrastructure', 'documentation', name='tooldomain', create_type=False), default='filesystem'),
        sa.Column('tags', postgresql.JSON, nullable=True),
        sa.Column('qdrant_id', sa.String(255), nullable=True),
        sa.Column('always_on', sa.Boolean, default=False),
        sa.Column('blacklisted', sa.Boolean, default=False),
        sa.Column('is_active', sa.Boolean, default=True),
        sa.Column('usage_count', sa.Integer, default=0),
        sa.Column('last_used_at', sa.DateTime, nullable=True),
        sa.Column('created_at', sa.DateTime, server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime, server_default=sa.text('now()'), onupdate=sa.text('now()')),
        sa.UniqueConstraint('name', 'tenant_id', name='ix_tools_name_tenant'),
    )
    op.create_index('ix_tools_tenant_id', 'tools', ['tenant_id'])
    op.create_index('ix_tools_server_id', 'tools', ['server_id'])
    op.create_index('ix_tools_domain', 'tools', ['domain'])
    op.create_index('ix_tools_qdrant_id', 'tools', ['qdrant_id'])

    op.create_table(
        'sessions',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('uuid_generate_v4()')),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('tenants.id', ondelete='CASCADE'), nullable=False),
        sa.Column('agent_id', sa.String(255), nullable=True),
        sa.Column('task_intent', sa.Text, nullable=True),
        sa.Column('task_intent_embedding', postgresql.JSON, nullable=True),
        sa.Column('taxonomy', sa.String(128), nullable=True),
        sa.Column('phase', postgresql.ENUM('exploration', 'execution', 'verification', 'integration', name='taskphase', create_type=False), default='exploration'),
        sa.Column('active_tool_ids', postgresql.JSON, nullable=True),
        sa.Column('tool_call_history', postgresql.JSON, nullable=True),
        sa.Column('message_window', postgresql.JSON, nullable=True),
        sa.Column('turn_count', sa.Integer, default=0),
        sa.Column('context_hash', sa.String(64), nullable=True),
        sa.Column('last_activity_at', sa.DateTime, server_default=sa.text('now()')),
        sa.Column('created_at', sa.DateTime, server_default=sa.text('now()')),
        sa.Column('ended_at', sa.DateTime, nullable=True),
    )
    op.create_index('ix_sessions_tenant_id', 'sessions', ['tenant_id'])
    op.create_index('ix_sessions_agent_id', 'sessions', ['agent_id'])
    op.create_index('ix_sessions_created_at', 'sessions', ['created_at'])

    op.create_table(
        'tool_calls',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('uuid_generate_v4()')),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('tenants.id', ondelete='CASCADE'), nullable=False),
        sa.Column('session_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('sessions.id', ondelete='CASCADE'), nullable=False),
        sa.Column('tool_name', sa.String(255), nullable=False),
        sa.Column('tool_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('tools.id', ondelete='SET NULL'), nullable=True),
        sa.Column('was_in_filtered_set', sa.Boolean, default=True),
        sa.Column('success', sa.Boolean, nullable=True),
        sa.Column('duration_ms', sa.Integer, nullable=True),
        sa.Column('phase_at_call', postgresql.ENUM('exploration', 'execution', 'verification', 'integration', name='taskphase', create_type=False), default='exploration'),
        sa.Column('error_message', sa.Text, nullable=True),
        sa.Column('created_at', sa.DateTime, server_default=sa.text('now()')),
    )
    op.create_index('ix_tool_calls_session_id', 'tool_calls', ['session_id'])
    op.create_index('ix_tool_calls_tenant_id', 'tool_calls', ['tenant_id'])
    op.create_index('ix_tool_calls_tool_name', 'tool_calls', ['tool_name'])
    op.create_index('ix_tool_calls_created_at', 'tool_calls', ['created_at'])

    op.create_table(
        'audit_logs',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('uuid_generate_v4()')),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('tenants.id', ondelete='CASCADE'), nullable=False),
        sa.Column('session_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('sessions.id', ondelete='SET NULL'), nullable=True),
        sa.Column('event_type', sa.String(64), nullable=False),
        sa.Column('tool_name', sa.String(255), nullable=True),
        sa.Column('was_in_filtered_set', sa.Boolean, nullable=True),
        sa.Column('success', sa.Boolean, nullable=True),
        sa.Column('duration_ms', sa.Integer, nullable=True),
        sa.Column('phase', sa.String(32), nullable=True),
        sa.Column('metadata', postgresql.JSONB, nullable=True),
        sa.Column('created_at', sa.DateTime, server_default=sa.text('now()'), nullable=False),
        postgresql_partition_by='RANGE (created_at)',
    )
    op.create_index('ix_audit_logs_tenant_id', 'audit_logs', ['tenant_id'])
    op.create_index('ix_audit_logs_session_id', 'audit_logs', ['session_id'])
    op.create_index('ix_audit_logs_created_at', 'audit_logs', ['created_at'])

    op.execute("""
        CREATE TABLE audit_logs_default PARTITION OF audit_logs DEFAULT;
    """)

    op.create_table(
        'tool_transitions',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('uuid_generate_v4()')),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('tenants.id', ondelete='CASCADE'), nullable=False),
        sa.Column('from_tool', sa.String(255), nullable=False),
        sa.Column('to_tool', sa.String(255), nullable=False),
        sa.Column('observation_count', sa.Integer, default=0),
        sa.Column('probability', sa.Float, default=0.0),
        sa.Column('created_at', sa.DateTime, server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime, server_default=sa.text('now()'), onupdate=sa.text('now()')),
        sa.UniqueConstraint('tenant_id', 'from_tool', 'to_tool', name='ix_tool_transitions_pair'),
    )
    op.create_index('ix_tool_transitions_tenant_id', 'tool_transitions', ['tenant_id'])
    op.create_index('ix_tool_transitions_from_tool', 'tool_transitions', ['from_tool'])

    op.execute("""
        CREATE OR REPLACE FUNCTION set_current_tenant()
        RETURNS void AS $$
        BEGIN
            IF current_setting('app.current_tenant_id', true) IS NOT NULL THEN
                PERFORM set_config('app.current_tenant_id', current_setting('app.current_tenant_id', true), true);
            END IF;
        END;
        $$ LANGUAGE plpgsql;
    """)

    op.execute("""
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
    """)

    tables_rls = ['api_keys', 'mcp_servers', 'tools', 'sessions', 'tool_calls', 'audit_logs', 'tool_transitions']
    for table in tables_rls:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"""
            DROP POLICY IF EXISTS tenant_isolation_{table} ON {table};
            CREATE POLICY tenant_isolation_{table} ON {table}
            FOR ALL USING (tenant_id::text = current_setting('app.current_tenant_id'));
        """)
        op.execute(f"""
            DROP TRIGGER IF EXISTS enforce_tenant_{table} ON {table};
            CREATE TRIGGER enforce_tenant_{table}
            BEFORE INSERT OR UPDATE ON {table}
            FOR EACH ROW EXECUTE FUNCTION enforce_tenantisolation();
        """)

    op.execute("ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;")
    op.execute("""
        DROP POLICY IF EXISTS tenant_access ON tenants;
        CREATE POLICY tenant_access ON tenants
        FOR ALL USING (id::text = current_setting('app.current_tenant_id'));
    """)


def downgrade() -> None:
    pass