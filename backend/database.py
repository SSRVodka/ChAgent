from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from config import get_settings

settings = get_settings()

engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False} if "sqlite" in settings.database_url else {},
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _migrate_sqlite() -> None:
    """Add new columns to existing SQLite DB without Alembic."""
    if "sqlite" not in settings.database_url:
        return
    import sqlite3

    db_path = settings.database_url.split("sqlite:///")[-1].lstrip("./")
    if settings.database_url.startswith("sqlite:///./"):
        db_path = settings.database_url[len("sqlite:///./"):]
    elif settings.database_url.startswith("sqlite:///"):
        db_path = settings.database_url[len("sqlite:///"):]

    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    def add_col(table: str, col: str, dtype: str) -> None:
        cur.execute(f"PRAGMA table_info({table})")
        existing = {row[1] for row in cur.fetchall()}
        if col not in existing:
            cur.execute(f"ALTER TABLE {table} ADD COLUMN {col} {dtype}")
            print(f"[db] ALTER TABLE {table} ADD COLUMN {col}")

    def has_table(table: str) -> bool:
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,))
        return cur.fetchone() is not None

    def has_rating_actor_unique_index() -> bool:
        cur.execute("PRAGMA index_list(teach_hub_ratings)")
        indexes = cur.fetchall()
        for _, index_name, is_unique, *_ in indexes:
            if not is_unique:
                continue
            cur.execute(f"PRAGMA index_info({index_name})")
            columns = [row[2] for row in cur.fetchall()]
            if columns == ["skill_id", "actor_type", "actor_id"]:
                return True
        return False

    try:
        add_col("conversations", "input_tokens", "INTEGER NOT NULL DEFAULT 0")
        add_col("conversations", "output_tokens", "INTEGER NOT NULL DEFAULT 0")
        add_col("conversations", "system_prompt", "TEXT")
        add_col("students", "daily_token_limit", "INTEGER")
        add_col("students", "profile_updated_at", "DATETIME")
        add_col("students", "hashed_password", "TEXT")
        add_col("sessions", "mode", "VARCHAR(32)")
        add_col("sessions", "doc_path", "TEXT")
        add_col("sessions", "doc_media_type", "VARCHAR(64)")
        if has_table("teach_hub_ratings"):
            add_col("teach_hub_ratings", "actor_type", "TEXT NOT NULL DEFAULT 'legacy'")
            add_col("teach_hub_ratings", "actor_id", "TEXT NOT NULL DEFAULT ''")
            add_col("teach_hub_ratings", "updated_at", "DATETIME")
            cur.execute(
                """
                UPDATE teach_hub_ratings
                SET actor_type = COALESCE(NULLIF(actor_type, ''), 'legacy'),
                    actor_id = CASE
                        WHEN actor_type = 'legacy' AND (actor_id IS NULL OR actor_id = '')
                        THEN 'legacy-rating-' || id
                        ELSE actor_id
                    END,
                    updated_at = COALESCE(updated_at, created_at)
                """
            )

            cur.execute("PRAGMA table_info(teach_hub_ratings)")
            rating_cols = {row[1] for row in cur.fetchall()}
            if "comment" in rating_cols and has_table("teach_hub_comments"):
                legacy_rows = cur.execute(
                    """
                    SELECT id, skill_id, actor_type, actor_id, rater_name, comment, created_at
                    FROM teach_hub_ratings
                    WHERE TRIM(COALESCE(comment, '')) != ''
                    """
                ).fetchall()
                for rating_id, skill_id, actor_type, actor_id, rater_name, comment, created_at in legacy_rows:
                    exists = cur.execute(
                        """
                        SELECT 1 FROM teach_hub_comments
                        WHERE skill_id = ? AND actor_type = ? AND actor_id = ? AND content = ?
                        LIMIT 1
                        """,
                        (skill_id, actor_type, actor_id, comment),
                    ).fetchone()
                    if exists:
                        continue
                    cur.execute(
                        """
                        INSERT INTO teach_hub_comments (
                            skill_id, actor_type, actor_id, author_name, content, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (skill_id, actor_type, actor_id, rater_name or f"legacy-user-{rating_id}", comment, created_at),
                    )

            if not has_rating_actor_unique_index():
                cur.execute(
                    """
                    CREATE UNIQUE INDEX uq_teach_hub_rating_actor
                    ON teach_hub_ratings (skill_id, actor_type, actor_id)
                    """
                )
        if has_table("teach_hub_skills"):
            add_col("teach_hub_skills", "owner_actor_type", "TEXT")
            add_col("teach_hub_skills", "owner_actor_id", "TEXT")
        conn.commit()
    finally:
        conn.close()


def init_db():
    from models import teacher, student, conversation, skill, app_settings, textbook, teach_hub  # noqa: F401
    Base.metadata.create_all(bind=engine)
    _migrate_sqlite()
