from __future__ import annotations

import json
import math
import re
import secrets
from datetime import UTC, datetime
from html import escape
from html.parser import HTMLParser

from fastapi import HTTPException, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.cache import response_cache
from app.models import BlogPost, User, UserProfile
from app.services.profile_completion import require_complete_profile
from app.schemas.blog import (
    BlogAuthorRead,
    BlogListData,
    BlogPostDetailRead,
    BlogPostRead,
)
from app.services.storage import FileStorage, store_image

BLOG_COVER_MAX_BYTES = 5 * 1024 * 1024  # 5 MB

ALLOWED_HTML_TAGS = {
    "p",
    "br",
    "h1",
    "h2",
    "h3",
    "h4",
    "strong",
    "b",
    "em",
    "i",
    "u",
    "s",
    "ul",
    "ol",
    "li",
    "blockquote",
    "code",
    "pre",
    "a",
    "hr",
}
VOID_HTML_TAGS = {"br", "hr"}
SKIP_CONTENT_TAGS = {"script", "style", "iframe", "object", "embed", "svg"}


class _SafeBlogHtmlParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        if tag_l in SKIP_CONTENT_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0 or tag_l not in ALLOWED_HTML_TAGS:
            return
        if tag_l == "a":
            href = ""
            for k, v in attrs:
                if k.lower() == "href" and v:
                    cleaned = v.strip()
                    if cleaned.startswith(("http://", "https://", "/")):
                        href = cleaned
                    break
            if href:
                self.parts.append(
                    f'<a href="{escape(href, quote=True)}" target="_blank" rel="noopener noreferrer">'
                )
            else:
                self.parts.append("<a>")
        elif tag_l in VOID_HTML_TAGS:
            self.parts.append(f"<{tag_l}>")
        else:
            self.parts.append(f"<{tag_l}>")

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l in SKIP_CONTENT_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth > 0 or tag_l not in ALLOWED_HTML_TAGS or tag_l in VOID_HTML_TAGS:
            return
        self.parts.append(f"</{tag_l}>")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        self.parts.append(escape(data))


def sanitize_blog_html(raw_html: str) -> str:
    parser = _SafeBlogHtmlParser()
    parser.feed(raw_html or "")
    parser.close()
    cleaned = "".join(parser.parts).strip()
    return cleaned


def compute_read_time(html_content: str) -> str:
    plain = re.sub(r"<[^>]+>", " ", html_content)
    words = len([w for w in plain.split() if w.strip()])
    minutes = max(1, math.ceil(words / 200))
    return f"{minutes} min read"


def parse_tags(raw_tags: str | None) -> list[str]:
    if not raw_tags:
        return []
    text = raw_tags.strip()
    if not text:
        return []
    items: list[str] = []
    if text.startswith("["):
        try:
            loaded = json.loads(text)
            if isinstance(loaded, list):
                items = [str(x).strip().lstrip("#") for x in loaded]
        except json.JSONDecodeError:
            items = []
    else:
        items = [part.strip().lstrip("#") for part in text.split(",")]
    seen: set[str] = set()
    result: list[str] = []
    for tag in items:
        clean = re.sub(r"\s+", " ", tag)[:30]
        if clean and clean.lower() not in seen:
            seen.add(clean.lower())
            result.append(clean)
        if len(result) >= 8:
            break
    return result


def _slugify(title: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:160]
    return base or "blog-post"


async def _unique_slug(db: AsyncSession, title: str) -> str:
    base = _slugify(title)
    candidate = base
    exists = await db.scalar(select(BlogPost.id).where(BlogPost.slug == candidate))
    if exists is None:
        return candidate
    for _ in range(5):
        candidate = f"{base[:150]}-{secrets.token_hex(3)}"
        exists = await db.scalar(select(BlogPost.id).where(BlogPost.slug == candidate))
        if exists is None:
            return candidate
    return f"{base[:140]}-{secrets.token_hex(5)}"


def _serialize_blog(post: BlogPost, storage: FileStorage | None = None) -> BlogPostRead:
    author = post.author
    profile = author.profile
    inst = profile.institution if profile else None
    uni_label = (inst.short_name or inst.name) if inst else None
    role_label = "Verified Creator" if (profile and profile.has_store) else "Student Contributor"
    avatar_url = storage.url(profile.profile_photo) if (storage and profile and profile.profile_photo) else None
    cover_url = storage.url(post.cover_image_key) if (storage and post.cover_image_key) else None
    try:
        tags_list = json.loads(post.tags) if post.tags else []
        if not isinstance(tags_list, list):
            tags_list = []
    except json.JSONDecodeError:
        tags_list = []

    return BlogPostRead(
        id=post.id,
        slug=post.slug,
        title=post.title,
        excerpt=post.excerpt,
        content=post.content,
        category=post.category,
        tags=[str(t) for t in tags_list],
        cover_image_url=cover_url,
        read_time=post.read_time,
        is_published=post.is_published,
        is_featured=post.is_featured,
        published_at=post.published_at,
        created_at=post.created_at,
        updated_at=post.updated_at,
        author=BlogAuthorRead(
            id=author.id,
            name=author.full_name,
            username=author.username,
            role=role_label,
            university=uni_label,
            avatar_url=avatar_url,
        ),
    )


def _blog_query():
    return select(BlogPost).options(
        selectinload(BlogPost.author)
        .selectinload(User.profile)
        .selectinload(UserProfile.institution)
    )


async def list_public_blogs(
    db: AsyncSession,
    storage: FileStorage | None = None,
    *,
    search: str | None = None,
    category: str | None = None,
    tag: str | None = None,
    page: int = 1,
    limit: int = 12,
) -> BlogListData:
    conditions = [BlogPost.is_published.is_(True)]
    if search and search.strip():
        q = f"%{search.strip()}%"
        conditions.append(
            or_(
                BlogPost.title.ilike(q),
                BlogPost.excerpt.ilike(q),
                BlogPost.tags.ilike(q),
            )
        )
    if category and category.strip():
        conditions.append(BlogPost.category.ilike(category.strip()))
    if tag and tag.strip():
        conditions.append(BlogPost.tags.ilike(f"%{tag.strip()}%"))

    total = int((await db.scalar(select(func.count(BlogPost.id)).where(*conditions))) or 0)
    total_pages = max(1, math.ceil(total / limit)) if total > 0 else 1
    offset = (page - 1) * limit

    rows = list(
        (
            await db.scalars(
                _blog_query()
                .where(*conditions)
                .order_by(BlogPost.is_featured.desc(), BlogPost.published_at.desc(), BlogPost.id.desc())
                .offset(offset)
                .limit(limit)
            )
        ).all()
    )
    return BlogListData(
        total=total,
        page=page,
        limit=limit,
        total_pages=total_pages,
        items=[_serialize_blog(r, storage) for r in rows],
    )


async def get_public_blog_by_slug(
    db: AsyncSession, slug: str, storage: FileStorage | None = None
) -> BlogPostDetailRead:
    post = await db.scalar(
        _blog_query().where(BlogPost.slug == slug, BlogPost.is_published.is_(True))
    )
    if post is None:
        raise HTTPException(404, "Blog article not found")

    related_rows = list(
        (
            await db.scalars(
                _blog_query()
                .where(
                    BlogPost.is_published.is_(True),
                    BlogPost.id != post.id,
                    BlogPost.category == post.category,
                )
                .order_by(BlogPost.published_at.desc(), BlogPost.id.desc())
                .limit(3)
            )
        ).all()
    )
    base = _serialize_blog(post, storage)
    return BlogPostDetailRead(
        **base.model_dump(),
        related_posts=[_serialize_blog(r, storage) for r in related_rows],
    )


async def list_my_blogs(
    db: AsyncSession, user: User, storage: FileStorage | None = None
) -> list[BlogPostRead]:
    rows = list(
        (
            await db.scalars(
                _blog_query()
                .where(BlogPost.author_user_id == user.id)
                .order_by(BlogPost.updated_at.desc(), BlogPost.id.desc())
            )
        ).all()
    )
    return [_serialize_blog(r, storage) for r in rows]


async def create_my_blog(
    db: AsyncSession,
    user: User,
    *,
    title: str,
    excerpt: str,
    content: str,
    category: str,
    tags_raw: str | None,
    is_published: bool,
    cover_image: UploadFile | None,
    storage: FileStorage,
) -> BlogPostRead:
    require_complete_profile(user, "publish or manage blog articles")
    clean_title = title.strip()
    if len(clean_title) < 4 or len(clean_title) > 220:
        raise HTTPException(422, "Title must be between 4 and 220 characters.")

    sanitized_html = sanitize_blog_html(content)
    plain_text = re.sub(r"<[^>]+>", " ", sanitized_html).strip()
    if len(plain_text) < 20:
        raise HTTPException(422, "Blog content must be at least 20 characters long.")

    clean_excerpt = excerpt.strip()
    if not clean_excerpt:
        clean_excerpt = plain_text[:220] + ("..." if len(plain_text) > 220 else "")
    clean_excerpt = clean_excerpt[:500]

    clean_category = (category or "Study Tips").strip()[:80] or "Study Tips"
    tags_list = parse_tags(tags_raw)

    cover_key: str | None = None
    if cover_image is not None and cover_image.filename:
        cover_key = await store_image(
            storage,
            cover_image,
            "blog_cover",
            max_bytes=BLOG_COVER_MAX_BYTES,
            label="Blog cover image",
            owner_id=user.id,
        )

    slug = await _unique_slug(db, clean_title)
    post = BlogPost(
        author_user_id=user.id,
        slug=slug,
        title=clean_title,
        excerpt=clean_excerpt,
        content=sanitized_html,
        category=clean_category,
        tags=json.dumps(tags_list),
        cover_image_key=cover_key,
        read_time=compute_read_time(sanitized_html),
        is_published=is_published,
        published_at=datetime.now(UTC),
    )
    db.add(post)
    await db.commit()
    loaded = await db.scalar(_blog_query().where(BlogPost.id == post.id))
    assert loaded is not None
    response_cache.invalidate_prefix("blogs:")
    return _serialize_blog(loaded, storage)


async def update_my_blog(
    db: AsyncSession,
    user: User,
    blog_id: int,
    *,
    title: str | None = None,
    excerpt: str | None = None,
    content: str | None = None,
    category: str | None = None,
    tags_raw: str | None = None,
    is_published: bool | None = None,
    cover_image: UploadFile | None = None,
    storage: FileStorage,
) -> BlogPostRead:
    post = await db.scalar(_blog_query().where(BlogPost.id == blog_id))
    if post is None:
        raise HTTPException(404, "Blog article not found")
    if post.author_user_id != user.id:
        raise HTTPException(403, "You can only edit your own blog articles")

    if title is not None:
        clean_title = title.strip()
        if len(clean_title) < 4 or len(clean_title) > 220:
            raise HTTPException(422, "Title must be between 4 and 220 characters.")
        post.title = clean_title

    if content is not None:
        sanitized_html = sanitize_blog_html(content)
        plain_text = re.sub(r"<[^>]+>", " ", sanitized_html).strip()
        if len(plain_text) < 20:
            raise HTTPException(422, "Blog content must be at least 20 characters long.")
        post.content = sanitized_html
        post.read_time = compute_read_time(sanitized_html)

    if excerpt is not None:
        clean_excerpt = excerpt.strip()[:500]
        if clean_excerpt:
            post.excerpt = clean_excerpt

    if category is not None and category.strip():
        post.category = category.strip()[:80]

    if tags_raw is not None:
        post.tags = json.dumps(parse_tags(tags_raw))

    if is_published is not None:
        post.is_published = is_published

    old_cover = post.cover_image_key
    new_cover: str | None = None
    if cover_image is not None and cover_image.filename:
        new_cover = await store_image(
            storage,
            cover_image,
            "blog_cover",
            max_bytes=BLOG_COVER_MAX_BYTES,
            label="Blog cover image",
            owner_id=user.id,
        )
        post.cover_image_key = new_cover

    await db.commit()
    if new_cover and old_cover and old_cover != new_cover:
        await storage.delete(old_cover)
    loaded = await db.scalar(_blog_query().where(BlogPost.id == post.id))
    assert loaded is not None
    response_cache.invalidate_prefix("blogs:")
    return _serialize_blog(loaded, storage)


async def delete_my_blog(
    db: AsyncSession,
    user: User,
    blog_id: int,
    storage: FileStorage,
) -> None:
    post = await db.get(BlogPost, blog_id)
    if post is None:
        raise HTTPException(404, "Blog article not found")
    if post.author_user_id != user.id:
        raise HTTPException(403, "You can only delete your own blog articles")

    cover_key = post.cover_image_key
    await db.delete(post)
    await db.commit()
    if cover_key:
        await storage.delete(cover_key)
    response_cache.invalidate_prefix("blogs:")
