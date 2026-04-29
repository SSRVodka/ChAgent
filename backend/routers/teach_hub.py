import json
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel
from sqlalchemy.orm import Session as DBSession

from database import SessionLocal, get_db
from config import get_settings
from models.student import Student
from models.teacher import Teacher
from models.teach_hub import TeachHubComment, TeachHubRating, TeachHubSkill

router = APIRouter(prefix="/api/teach-hub", tags=["teach-hub"])
teach_hub_mcp = FastMCP("chagent-teach-hub", json_response=True, streamable_http_path="/")
mcp_app = teach_hub_mcp.streamable_http_app()
_mcp_session_context = None
auth_scheme = HTTPBearer(auto_error=False)
settings = get_settings()


@dataclass
class TeachHubActor:
    actor_type: str
    actor_id: str
    display_name: str


class TeachHubSkillCreate(BaseModel):
    name: str
    summary: str = ""
    author: str = ""
    uploader_name: str = ""
    tags: list[str] = []
    version: str = "1.0.0"
    skill_md: str


class TeachHubSkillUpdate(TeachHubSkillCreate):
    pass


class TeachHubRatingCreate(BaseModel):
    score: int


class TeachHubCommentCreate(BaseModel):
    content: str


class TeachHubCommentOut(BaseModel):
    author_name: str
    content: str
    created_at: Optional[str]


class TeachHubSkillOut(BaseModel):
    slug: str
    name: str
    summary: str
    author: str
    uploader_name: str
    tags: list[str]
    latest_version: str
    downloads: int
    average_rating: float
    rating_count: int
    created_at: Optional[str]
    updated_at: Optional[str]
    viewer_rating: Optional[int] = None
    can_edit: bool = False


class TeachHubSkillDetail(TeachHubSkillOut):
    skill_md: str
    comments: list[TeachHubCommentOut] = []


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or f"skill-{uuid.uuid4().hex[:8]}"


def _unique_slug(db: DBSession, name: str) -> str:
    base = _slugify(name)
    slug = base
    while db.query(TeachHubSkill).filter(TeachHubSkill.slug == slug).first():
        slug = f"{base}-{uuid.uuid4().hex[:6]}"
    return slug


def _loads_tags(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return [str(tag).strip() for tag in data if str(tag).strip()]
    except json.JSONDecodeError:
        pass
    return [tag.strip() for tag in raw.split(",") if tag.strip()]


def _dumps_tags(tags: list[str]) -> str:
    cleaned = []
    seen = set()
    for tag in tags:
        value = str(tag).strip()
        key = value.lower()
        if value and key not in seen:
            cleaned.append(value)
            seen.add(key)
    return json.dumps(cleaned, ensure_ascii=False)


def _to_datetime(value: Any) -> Optional[str]:
    if isinstance(value, datetime):
        return value.isoformat()
    return None


def _rating_stats(db: DBSession, skill_id: int) -> tuple[float, int]:
    ratings = db.query(TeachHubRating).filter(TeachHubRating.skill_id == skill_id).all()
    if not ratings:
        return 0.0, 0
    avg = sum(r.score for r in ratings) / len(ratings)
    return round(avg, 1), len(ratings)


def _viewer_rating(db: DBSession, skill_id: int, actor: Optional[TeachHubActor]) -> Optional[int]:
    if actor is None:
        return None
    rating = (
        db.query(TeachHubRating)
        .filter(
            TeachHubRating.skill_id == skill_id,
            TeachHubRating.actor_type == actor.actor_type,
            TeachHubRating.actor_id == actor.actor_id,
        )
        .first()
    )
    return rating.score if rating else None


def _comment_outputs(db: DBSession, skill_id: int) -> list[TeachHubCommentOut]:
    comments = (
        db.query(TeachHubComment)
        .filter(TeachHubComment.skill_id == skill_id)
        .order_by(TeachHubComment.created_at.asc(), TeachHubComment.id.asc())
        .all()
    )
    return [
        TeachHubCommentOut(
            author_name=comment.author_name or "",
            content=comment.content,
            created_at=_to_datetime(comment.created_at),
        )
        for comment in comments
    ]


def _can_edit(skill: TeachHubSkill, actor: Optional[TeachHubActor]) -> bool:
    if actor is None:
        return False
    if not skill.owner_actor_type or not skill.owner_actor_id:
        return False
    return skill.owner_actor_type == actor.actor_type and skill.owner_actor_id == actor.actor_id


def _to_out(
    db: DBSession,
    skill: TeachHubSkill,
    include_content: bool = False,
    actor: Optional[TeachHubActor] = None,
) -> TeachHubSkillOut:
    avg, count = _rating_stats(db, skill.id)
    data = {
        "slug": skill.slug,
        "name": skill.name,
        "summary": skill.summary or "",
        "author": skill.author or "",
        "uploader_name": skill.uploader_name or "",
        "tags": _loads_tags(skill.tags_json),
        "latest_version": skill.latest_version,
        "downloads": skill.downloads,
        "average_rating": avg,
        "rating_count": count,
        "created_at": _to_datetime(skill.created_at),
        "updated_at": _to_datetime(skill.updated_at),
        "viewer_rating": _viewer_rating(db, skill.id, actor),
        "can_edit": _can_edit(skill, actor),
    }
    if include_content:
        data["skill_md"] = skill.skill_md
        data["comments"] = _comment_outputs(db, skill.id)
        return TeachHubSkillDetail(**data)
    return TeachHubSkillOut(**data)


def _normalize_payload(data: dict, source_type: str) -> TeachHubSkillCreate:
    skill_md = data.get("skill_md") or data.get("content") or data.get("markdown")
    if not skill_md:
        raise HTTPException(status_code=400, detail="skill_md is required")
    tags = data.get("tags", [])
    if isinstance(tags, str):
        tags = _loads_tags(tags)
    if not isinstance(tags, list):
        tags = []
    name = str(data.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="name is required")
    return TeachHubSkillCreate(
        name=name,
        summary=str(data.get("summary") or data.get("description") or ""),
        author=str(data.get("author") or data.get("source") or ""),
        uploader_name=str(data.get("uploader_name") or data.get("uploader") or ""),
        tags=[str(tag) for tag in tags],
        version=str(data.get("version") or data.get("latest_version") or "1.0.0"),
        skill_md=str(skill_md),
    )


def _create_skill(
    db: DBSession,
    payload: TeachHubSkillCreate,
    source_type: str,
    actor: Optional[TeachHubActor] = None,
) -> TeachHubSkill:
    skill = TeachHubSkill(
        slug=_unique_slug(db, payload.name),
        name=payload.name.strip(),
        summary=payload.summary.strip(),
        author=payload.author.strip(),
        uploader_name=payload.uploader_name.strip() or (actor.display_name if actor else ""),
        tags_json=_dumps_tags(payload.tags),
        latest_version=payload.version.strip() or "1.0.0",
        skill_md=payload.skill_md.strip(),
        source_type=source_type,
        owner_actor_type=actor.actor_type if actor else None,
        owner_actor_id=actor.actor_id if actor else None,
    )
    db.add(skill)
    db.commit()
    db.refresh(skill)
    return skill


def _package(skill: TeachHubSkill) -> dict:
    return {
        "name": skill.name,
        "summary": skill.summary,
        "author": skill.author,
        "uploader_name": skill.uploader_name,
        "tags": _loads_tags(skill.tags_json),
        "version": skill.latest_version,
        "skill_md": skill.skill_md,
    }


def _list_skill_outputs(db: DBSession, query: str = "", tag: str = "") -> list[TeachHubSkillOut]:
    skills = db.query(TeachHubSkill).order_by(TeachHubSkill.created_at.desc()).all()
    query_l = query.strip().lower()
    tag_l = tag.strip().lower()
    result = []
    for skill in skills:
        tags = _loads_tags(skill.tags_json)
        haystack = " ".join([skill.name, skill.summary or "", skill.author or "", " ".join(tags)]).lower()
        if query_l and query_l not in haystack:
            continue
        if tag_l and tag_l not in [t.lower() for t in tags]:
            continue
        result.append(_to_out(db, skill))
    return result


def _resolve_actor(
    credentials: Optional[HTTPAuthorizationCredentials],
    db: DBSession,
) -> Optional[TeachHubActor]:
    if credentials is None or credentials.scheme.lower() != "bearer":
        return None
    try:
        payload = jwt.decode(credentials.credentials, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    except JWTError:
        return None

    if payload.get("type") == "student":
        student_id = payload.get("sub")
        if not student_id:
            return None
        student = db.query(Student).filter(Student.id == int(student_id)).first()
        if student is None:
            return None
        return TeachHubActor(actor_type="student", actor_id=str(student.id), display_name=student.name)

    username = payload.get("sub")
    if not username:
        return None
    teacher = db.query(Teacher).filter(Teacher.username == username).first()
    if teacher is None:
        return None
    return TeachHubActor(actor_type="teacher", actor_id=str(teacher.id), display_name=teacher.username)


def get_optional_actor(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(auth_scheme),
    db: DBSession = Depends(get_db),
) -> Optional[TeachHubActor]:
    return _resolve_actor(credentials, db)


def require_actor(actor: Optional[TeachHubActor] = Depends(get_optional_actor)) -> TeachHubActor:
    if actor is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Login required",
        )
    return actor


async def start_mcp_session_manager() -> None:
    global _mcp_session_context
    if _mcp_session_context is None:
        _mcp_session_context = teach_hub_mcp.session_manager.run()
        await _mcp_session_context.__aenter__()


async def stop_mcp_session_manager() -> None:
    global _mcp_session_context
    if _mcp_session_context is not None:
        await _mcp_session_context.__aexit__(None, None, None)
        _mcp_session_context = None


@router.get("/skills", response_model=list[TeachHubSkillOut])
def list_skills(
    query: str = "",
    tag: str = "",
    db: DBSession = Depends(get_db),
    actor: Optional[TeachHubActor] = Depends(get_optional_actor),
):
    skills = db.query(TeachHubSkill).order_by(TeachHubSkill.created_at.desc()).all()
    query_l = query.strip().lower()
    tag_l = tag.strip().lower()
    result = []
    for skill in skills:
        tags = _loads_tags(skill.tags_json)
        haystack = " ".join([skill.name, skill.summary or "", skill.author or "", " ".join(tags)]).lower()
        if query_l and query_l not in haystack:
            continue
        if tag_l and tag_l not in [t.lower() for t in tags]:
            continue
        result.append(_to_out(db, skill, actor=actor))
    return result


@router.post("/skills", response_model=TeachHubSkillDetail, status_code=201)
def create_inline_skill(
    payload: TeachHubSkillCreate,
    db: DBSession = Depends(get_db),
    actor: Optional[TeachHubActor] = Depends(get_optional_actor),
):
    if not payload.name.strip() or not payload.skill_md.strip():
        raise HTTPException(status_code=400, detail="name and skill_md are required")
    return _to_out(db, _create_skill(db, payload, "inline", actor), include_content=True, actor=actor)


@router.post("/skills/upload/json", response_model=TeachHubSkillDetail, status_code=201)
async def upload_json_skill(
    file: UploadFile = File(...),
    db: DBSession = Depends(get_db),
    actor: Optional[TeachHubActor] = Depends(get_optional_actor),
):
    if not file.filename.lower().endswith(".json"):
        raise HTTPException(status_code=400, detail="Only JSON files are supported")
    try:
        data = json.loads((await file.read()).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="Invalid JSON file")
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="JSON root must be an object")
    payload = _normalize_payload(data, "json")
    return _to_out(db, _create_skill(db, payload, "json", actor), include_content=True, actor=actor)


@router.post("/skills/upload/markdown", response_model=TeachHubSkillDetail, status_code=201)
async def upload_markdown_skill(
    name: str = Form(...),
    summary: str = Form(""),
    author: str = Form(""),
    uploader_name: str = Form(""),
    tags: str = Form(""),
    version: str = Form("1.0.0"),
    file: UploadFile = File(...),
    db: DBSession = Depends(get_db),
    actor: Optional[TeachHubActor] = Depends(get_optional_actor),
):
    if file.filename and not file.filename.lower().endswith(".md"):
        raise HTTPException(status_code=400, detail="Only Markdown files are supported")
    try:
        skill_md = (await file.read()).decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="Markdown file must be UTF-8")
    payload = TeachHubSkillCreate(
        name=name,
        summary=summary,
        author=author,
        uploader_name=uploader_name,
        tags=_loads_tags(tags),
        version=version,
        skill_md=skill_md,
    )
    return _to_out(db, _create_skill(db, payload, "markdown", actor), include_content=True, actor=actor)


@router.put("/skills/{slug}", response_model=TeachHubSkillDetail)
def update_skill(
    slug: str,
    payload: TeachHubSkillUpdate,
    db: DBSession = Depends(get_db),
    actor: TeachHubActor = Depends(require_actor),
):
    skill = db.query(TeachHubSkill).filter(TeachHubSkill.slug == slug).first()
    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")
    if not _can_edit(skill, actor):
        raise HTTPException(status_code=403, detail="Only the publisher can edit this skill")
    if not payload.name.strip() or not payload.skill_md.strip():
        raise HTTPException(status_code=400, detail="name and skill_md are required")
    skill.name = payload.name.strip()
    skill.summary = payload.summary.strip()
    skill.author = payload.author.strip()
    skill.uploader_name = skill.uploader_name or actor.display_name
    skill.tags_json = _dumps_tags(payload.tags)
    skill.latest_version = payload.version.strip() or "1.0.0"
    skill.skill_md = payload.skill_md.strip()
    db.commit()
    db.refresh(skill)
    return _to_out(db, skill, include_content=True, actor=actor)


@router.get("/skills/{slug}", response_model=TeachHubSkillDetail)
def get_skill(
    slug: str,
    db: DBSession = Depends(get_db),
    actor: Optional[TeachHubActor] = Depends(get_optional_actor),
):
    skill = db.query(TeachHubSkill).filter(TeachHubSkill.slug == slug).first()
    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")
    return _to_out(db, skill, include_content=True, actor=actor)


@router.get("/skills/{slug}/download")
def download_skill(slug: str, db: DBSession = Depends(get_db)):
    skill = db.query(TeachHubSkill).filter(TeachHubSkill.slug == slug).first()
    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")
    skill.downloads += 1
    db.commit()
    filename = f"{skill.slug}-{skill.latest_version}.json"
    return JSONResponse(
        _package(skill),
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/skills/{slug}/skill.md")
def download_skill_markdown(slug: str, db: DBSession = Depends(get_db)):
    skill = db.query(TeachHubSkill).filter(TeachHubSkill.slug == slug).first()
    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")
    skill.downloads += 1
    db.commit()
    return PlainTextResponse(
        skill.skill_md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{skill.slug}.md"'},
    )


@router.post("/skills/{slug}/ratings", response_model=TeachHubSkillOut)
def rate_skill(
    slug: str,
    payload: TeachHubRatingCreate,
    db: DBSession = Depends(get_db),
    actor: TeachHubActor = Depends(require_actor),
):
    skill = db.query(TeachHubSkill).filter(TeachHubSkill.slug == slug).first()
    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")
    if payload.score < 1 or payload.score > 5:
        raise HTTPException(status_code=400, detail="score must be between 1 and 5")
    rating = (
        db.query(TeachHubRating)
        .filter(
            TeachHubRating.skill_id == skill.id,
            TeachHubRating.actor_type == actor.actor_type,
            TeachHubRating.actor_id == actor.actor_id,
        )
        .first()
    )
    if rating:
        rating.score = payload.score
        rating.rater_name = actor.display_name
        rating.comment = rating.comment or ""
    else:
        db.add(
            TeachHubRating(
                skill_id=skill.id,
                actor_type=actor.actor_type,
                actor_id=actor.actor_id,
                rater_name=actor.display_name,
                score=payload.score,
                comment="",
            )
        )
    db.commit()
    db.refresh(skill)
    return _to_out(db, skill, actor=actor)


@router.post("/skills/{slug}/comments", response_model=TeachHubCommentOut, status_code=201)
def comment_skill(
    slug: str,
    payload: TeachHubCommentCreate,
    db: DBSession = Depends(get_db),
    actor: TeachHubActor = Depends(require_actor),
):
    skill = db.query(TeachHubSkill).filter(TeachHubSkill.slug == slug).first()
    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")
    content = payload.content.strip()
    if not content:
        raise HTTPException(status_code=400, detail="content is required")
    comment = TeachHubComment(
        skill_id=skill.id,
        actor_type=actor.actor_type,
        actor_id=actor.actor_id,
        author_name=actor.display_name,
        content=content,
    )
    db.add(comment)
    db.commit()
    db.refresh(comment)
    return TeachHubCommentOut(
        author_name=comment.author_name,
        content=comment.content,
        created_at=_to_datetime(comment.created_at),
    )


@router.get("/mcp-info")
def mcp_info():
    return {
        "name": "chagent-teach-hub",
        "transport": "streamable-http",
        "endpoint": "/api/teach-hub/mcp/",
        "tools": ["search_skills", "get_skill_package", "download_skill_markdown", "upload_skill_package"],
    }


@teach_hub_mcp.tool()
def search_skills(query: str = "", tag: str = "") -> list[dict]:
    """Search Teach Hub skills by free-text query and optional tag."""
    db = SessionLocal()
    try:
        return [skill.model_dump() for skill in _list_skill_outputs(db, query, tag)]
    finally:
        db.close()


@teach_hub_mcp.tool()
def get_skill_package(slug: str) -> dict:
    """Return one Teach Hub skill package as JSON-compatible data."""
    db = SessionLocal()
    try:
        skill = db.query(TeachHubSkill).filter(TeachHubSkill.slug == slug).first()
        if not skill:
            return {"error": "Skill not found"}
        return _package(skill)
    finally:
        db.close()


@teach_hub_mcp.tool()
def download_skill_markdown(slug: str) -> str:
    """Return one Teach Hub skill as SKILL.md text and count a download."""
    db = SessionLocal()
    try:
        skill = db.query(TeachHubSkill).filter(TeachHubSkill.slug == slug).first()
        if not skill:
            return "Skill not found"
        skill.downloads += 1
        db.commit()
        return skill.skill_md
    finally:
        db.close()


@teach_hub_mcp.tool()
def upload_skill_package(
    name: str,
    skill_md: str,
    summary: str = "",
    author: str = "",
    uploader_name: str = "",
    tags: list[str] | None = None,
    version: str = "1.0.0",
) -> dict:
    """Upload a Teach Hub skill package through MCP."""
    if not name.strip() or not skill_md.strip():
        return {"error": "name and skill_md are required"}
    db = SessionLocal()
    try:
        payload = TeachHubSkillCreate(
            name=name,
            summary=summary,
            author=author,
            uploader_name=uploader_name,
            tags=tags or [],
            version=version,
            skill_md=skill_md,
        )
        skill = _create_skill(db, payload, "mcp")
        return _to_out(db, skill, include_content=True).model_dump()
    finally:
        db.close()
