from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.sql import func

from database import Base


class TeachHubSkill(Base):
    __tablename__ = "teach_hub_skills"

    id = Column(Integer, primary_key=True, index=True)
    slug = Column(String, unique=True, index=True, nullable=False)
    name = Column(String, nullable=False)
    summary = Column(Text, nullable=False, default="")
    author = Column(String, nullable=False, default="")
    uploader_name = Column(String, nullable=False, default="")
    tags_json = Column(Text, nullable=False, default="[]")
    latest_version = Column(String, nullable=False, default="1.0.0")
    skill_md = Column(Text, nullable=False)
    source_type = Column(String, nullable=False, default="inline")
    owner_actor_type = Column(String, nullable=True)
    owner_actor_id = Column(String, nullable=True)
    downloads = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class TeachHubRating(Base):
    __tablename__ = "teach_hub_ratings"
    __table_args__ = (
        UniqueConstraint("skill_id", "actor_type", "actor_id", name="uq_teach_hub_rating_actor"),
    )

    id = Column(Integer, primary_key=True, index=True)
    skill_id = Column(Integer, ForeignKey("teach_hub_skills.id"), nullable=False, index=True)
    actor_type = Column(String, nullable=False)
    actor_id = Column(String, nullable=False)
    rater_name = Column(String, nullable=False, default="")
    score = Column(Integer, nullable=False)
    # Keep the legacy column mapped so older SQLite schemas with NOT NULL constraint remain writable.
    comment = Column(Text, nullable=False, default="")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class TeachHubComment(Base):
    __tablename__ = "teach_hub_comments"

    id = Column(Integer, primary_key=True, index=True)
    skill_id = Column(Integer, ForeignKey("teach_hub_skills.id"), nullable=False, index=True)
    actor_type = Column(String, nullable=False)
    actor_id = Column(String, nullable=False)
    author_name = Column(String, nullable=False, default="")
    content = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
