from datetime import timedelta
from pathlib import Path
from secrets import token_hex

import asyncpg

from .placement import PlacementResult


class Storage:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def initialize(self):
        schema = Path(__file__).with_name("migrations") / "001_initial.sql"
        async with self.pool.acquire() as connection, connection.transaction():
            await connection.execute(schema.read_text(encoding="utf-8"))

    async def start_profile(self, chat_id: int) -> asyncpg.Record:
        await self.pool.execute(
            "INSERT INTO users (chat_id, profile_key) VALUES ($1, $2) "
            "ON CONFLICT (chat_id) DO NOTHING",
            chat_id,
            token_hex(8),
        )
        return await self.profile(chat_id)

    async def profile(self, chat_id: int) -> asyncpg.Record | None:
        return await self.pool.fetchrow("SELECT * FROM users WHERE chat_id = $1", chat_id)

    async def save_name(self, chat_id: int, name: str, message_id: int):
        await self.pool.execute(
            "UPDATE users SET name = $2, stage = 'age', last_profile_message_id = $3 "
            "WHERE chat_id = $1",
            chat_id,
            name,
            message_id,
        )

    async def save_age(self, chat_id: int, age: int, message_id: int):
        await self.pool.execute(
            "UPDATE users SET age = $2, stage = 'bio', last_profile_message_id = $3 "
            "WHERE chat_id = $1",
            chat_id,
            age,
            message_id,
        )

    async def save_bio(self, chat_id: int, bio: str, message_id: int):
        await self.pool.execute(
            "UPDATE users SET bio = $2, stage = 'test_ready', last_profile_message_id = $3 "
            "WHERE chat_id = $1",
            chat_id,
            bio,
            message_id,
        )

    async def start_test(self, chat_id: int):
        await self.pool.execute("UPDATE users SET stage = 'test' WHERE chat_id = $1", chat_id)

    async def save_answer(self, chat_id: int, result: PlacementResult):
        if result.level is None:
            await self.pool.execute(
                "UPDATE users SET test_position = $2, test_score = $3 WHERE chat_id = $1",
                chat_id,
                result.next_position,
                result.score,
            )
            return
        await self.pool.execute(
            """
            UPDATE users
            SET stage = 'active', level = $2, passed_a1 = $3,
                test_position = $4, test_score = 0,
                contact_kind = 'welcome', contact_at = now()
            WHERE chat_id = $1
            """,
            chat_id,
            result.level,
            result.passed_a1,
            result.next_position,
        )

    async def delete_profile(self, chat_id: int):
        await self.pool.execute("DELETE FROM users WHERE chat_id = $1", chat_id)

    async def history(self, chat_id: int) -> list[dict[str, str]]:
        rows = await self.pool.fetch(
            """
            SELECT role, content FROM messages
            WHERE chat_id = $1 ORDER BY telegram_message_id DESC LIMIT 12
            """,
            chat_id,
        )
        return [dict(row) for row in reversed(rows)]

    async def record_user_message(
        self, chat_id: int, message_id: int, content: str, delay: timedelta
    ) -> int | None:
        return await self.pool.fetchval(
            """
            WITH added AS (
                INSERT INTO messages VALUES ($1, $2, 'user', $3)
                ON CONFLICT DO NOTHING
                RETURNING chat_id
            )
            UPDATE users
            SET turn_count = turn_count + 1,
                contact_kind = CASE WHEN reminders_enabled THEN 'reminder' END,
                contact_at = CASE WHEN reminders_enabled THEN now() + $4::interval END
            WHERE chat_id IN (SELECT chat_id FROM added)
            RETURNING turn_count
            """,
            chat_id,
            message_id,
            content,
            delay,
        )

    async def record_bot_message(
        self,
        chat_id: int,
        message_id: int,
        content: str,
        *,
        contact: str | None = None,
        delay: timedelta | None = None,
    ):
        async with self.pool.acquire() as connection, connection.transaction():
            await connection.execute(
                "INSERT INTO messages VALUES ($1, $2, 'assistant', $3) ON CONFLICT DO NOTHING",
                chat_id,
                message_id,
                content,
            )
            if contact is not None:
                # Once a reminder is delivered, wait for the user to return before scheduling more.
                await connection.execute(
                    """
                    UPDATE users
                    SET contact_kind = CASE WHEN $2::interval IS NOT NULL AND reminders_enabled
                                            THEN 'reminder' END,
                        contact_at = CASE WHEN reminders_enabled THEN now() + $2::interval END
                    WHERE chat_id = $1 AND contact_kind = $3
                    """,
                    chat_id,
                    delay,
                    contact,
                )

    async def set_reminders(self, chat_id: int, enabled: bool, delay: timedelta):
        await self.pool.execute(
            """
            UPDATE users
            SET reminders_enabled = $2,
                contact_kind = CASE WHEN contact_kind = 'welcome' THEN contact_kind
                                    WHEN $2 AND stage = 'active' THEN 'reminder' END,
                contact_at = CASE WHEN contact_kind = 'welcome' THEN contact_at
                                  WHEN $2 AND stage = 'active' THEN now() + $3::interval END
            WHERE chat_id = $1
            """,
            chat_id,
            enabled,
            delay,
        )

    async def touch(self, chat_id: int, delay: timedelta):
        await self.pool.execute(
            """
            UPDATE users SET contact_kind = 'reminder', contact_at = now() + $2::interval
            WHERE chat_id = $1 AND reminders_enabled AND stage = 'active'
                AND contact_kind IS DISTINCT FROM 'welcome'
            """,
            chat_id,
            delay,
        )

    async def due_chats(self) -> list[int]:
        rows = await self.pool.fetch(
            "SELECT chat_id FROM users WHERE contact_at <= now() ORDER BY contact_at LIMIT 20"
        )
        return [row["chat_id"] for row in rows]

    async def due_profile(self, chat_id: int) -> asyncpg.Record | None:
        return await self.pool.fetchrow(
            "SELECT * FROM users WHERE chat_id = $1 AND contact_at <= now()", chat_id
        )

    async def retry_contact(self, chat_id: int, delay: timedelta):
        await self.pool.execute(
            "UPDATE users SET contact_at = now() + $2::interval WHERE chat_id = $1",
            chat_id,
            delay,
        )

    async def stop_contact(self, chat_id: int):
        await self.pool.execute(
            "UPDATE users SET reminders_enabled = FALSE, contact_at = NULL, contact_kind = NULL "
            "WHERE chat_id = $1",
            chat_id,
        )

