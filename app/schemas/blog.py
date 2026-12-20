from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class BlogAuthorRead(BaseModel):
    id: int
    name: str
    username: str
    role: str = "Student Contributor"
    university: str | None = None
    avatar_url: str | None = None


class BlogPostRead(BaseModel):
    id: int
    slug: str
    title: str
    excerpt: str
    content: str
    category: str
    tags: list[str] = Field(default_factory=list)
    cover_image_url: str | None = None
    read_time: str
    is_published: bool
    is_featured: bool = False
    published_at: datetime
    created_at: datetime
    updated_at: datetime
    author: BlogAuthorRead


class BlogPostDetailRead(BlogPostRead):
    related_posts: list[BlogPostRead] = Field(default_factory=list)


class BlogListData(BaseModel):
    total: int
    page: int
    limit: int
    total_pages: int
    items: list[BlogPostRead] = Field(default_factory=list)
