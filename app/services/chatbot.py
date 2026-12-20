from __future__ import annotations

import math
import re
from dataclasses import dataclass
from difflib import SequenceMatcher

import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ChatbotFaq
from app.schemas.chatbot import ChatbotAskRead, ChatbotLinkRead

# Banglish / Bengali + common student phrasing -> English keyword expansion
SYNONYM_MAP: dict[str, list[str]] = {
    "kivabe": ["how"],
    "kemne": ["how"],
    "ki": ["what"],
    "kobe": ["when"],
    "kothay": ["where"],
    "keno": ["why"],
    "taka": ["money", "payment", "payout", "withdraw", "price"],
    "tk": ["money", "payment", "payout", "withdraw", "price"],
    "bdt": ["money", "payment", "payout", "withdraw", "price"],
    "khulbo": ["create", "register", "signup"],
    "banabo": ["create", "register", "signup"],
    "bhule": ["forgot", "reset"],
    "vule": ["forgot", "reset"],
    "gesi": ["forgot"],
    "ashe": ["receive", "arrive"],
    "ashena": ["did not receive"],
    "bechbo": ["sell"],
    "bikri": ["sell", "sales"],
    "kinte": ["buy", "purchase"],
    "kinbo": ["buy", "purchase"],
    "korte": ["do"],
    "pari": ["can"],
    "parbo": ["can"],
    "lagbe": ["need", "require"],
    "chay": ["want"],
    "chai": ["want"],
    "somossa": ["problem", "issue", "trouble"],
    "problem": ["issue", "trouble", "cannot"],
    "withdraw": ["payout", "withdrawal", "receive money"],
    "payout": ["withdraw", "money", "seller"],
    "bkash": ["payment", "payout", "withdraw"],
    "nagad": ["payment", "payout", "withdraw"],
    "signup": ["create account", "register"],
    "login": ["sign in"],
    "signin": ["sign in"],
    "bangla": ["language", "bangla"],
    "tutor": ["ai tutor", "notoloop ai"],
    "quiz": ["quiz generator", "mcq"],
    "mcq": ["multiple choice", "quiz"],
    "summary": ["summarize", "ai summary"],
    "refund": ["refund", "charged twice", "money back"],
    "copyright": ["copyright", "someone else", "infringement"],
    "delete": ["remove", "close", "delete"],
    "otp": ["otp", "verification", "email"],
    "pass": ["password"],
}

STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "am", "be", "to", "of", "in",
    "on", "for", "with", "and", "or", "do", "does", "did", "i", "my", "me", "you",
    "your", "can", "it", "this", "that", "how", "what", "why", "when", "where",
    "please", "pls", "tell", "about", "get", "have", "has",
}

GREETINGS = {
    "hi", "hello", "hey", "hii", "helo", "salam", "assalamu alaikum",
    "assalamualaikum", "good morning", "good evening", "good afternoon",
}
THANKS_WORDS = {"thanks", "thank you", "thx", "ty", "dhonnobad", "thank"}

_optional_embedder = None
_embedder_checked = False


def _get_optional_embedder():
    global _optional_embedder, _embedder_checked
    if _embedder_checked:
        return _optional_embedder
    _embedder_checked = True
    try:
        from sentence_transformers import SentenceTransformer  # type: ignore

        _optional_embedder = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")
    except Exception:
        _optional_embedder = None
    return _optional_embedder


def _tokenize(text: str, *, expand_synonyms: bool = False) -> list[str]:
    cleaned = re.sub(r"[^a-z0-9\u0980-\u09ff]+", " ", (text or "").lower())
    raw_tokens = [t for t in cleaned.split() if t and t not in STOPWORDS]
    if not expand_synonyms:
        return raw_tokens
    expanded: list[str] = []
    for tok in raw_tokens:
        expanded.append(tok)
        if tok in SYNONYM_MAP:
            for syn in SYNONYM_MAP[tok]:
                expanded.extend(syn.split())
    return expanded


def _trigrams(text: str) -> set[str]:
    s = f"  {re.sub(r'\\s+', ' ', (text or '').lower().strip())}  "
    if len(s) < 3:
        return {s}
    return {s[i : i + 3] for i in range(len(s) - 2)}


@dataclass
class _IndexedFaq:
    id: int
    code: str | None
    category: str
    question: str
    answer: str
    action_label: str | None
    action_url: str | None
    q_tokens: list[str]
    doc_tokens: list[str]
    q_trigrams: set[str]


class _ChatbotIndex:
    def __init__(self, rows: list[ChatbotFaq]) -> None:
        self.items: list[_IndexedFaq] = []
        self.vocab: dict[str, int] = {}
        self.idf: dict[str, float] = {}
        self.doc_tf_idf: np.ndarray | None = None
        self.doc_norms: np.ndarray | None = None
        self.avg_doc_len: float = 1.0
        self.semantic_matrix: np.ndarray | None = None

        if not rows:
            return

        df: dict[str, int] = {}
        for row in rows:
            q_text = f"{row.question} {row.keywords or ''} {row.category}"
            q_toks = _tokenize(q_text)
            a_toks = _tokenize(row.answer)
            # Weight question + keywords higher than answer body
            doc_toks = q_toks * 2 + a_toks
            item = _IndexedFaq(
                id=row.id,
                code=row.code,
                category=row.category,
                question=row.question,
                answer=row.answer,
                action_label=row.action_label,
                action_url=row.action_url,
                q_tokens=q_toks,
                doc_tokens=doc_toks,
                q_trigrams=_trigrams(row.question),
            )
            self.items.append(item)
            for term in set(doc_toks):
                df[term] = df.get(term, 0) + 1

        n_docs = len(self.items)
        self.avg_doc_len = sum(len(it.doc_tokens) for it in self.items) / max(1, n_docs)
        self.vocab = {term: idx for idx, term in enumerate(df.keys())}
        self.idf = {
            term: math.log(1.0 + (n_docs - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }

        mat = np.zeros((n_docs, len(self.vocab)), dtype=np.float32)
        for row_idx, item in enumerate(self.items):
            counts: dict[str, int] = {}
            for t in item.doc_tokens:
                counts[t] = counts.get(t, 0) + 1
            for term, cnt in counts.items():
                col = self.vocab[term]
                mat[row_idx, col] = (1.0 + math.log(cnt)) * self.idf[term]

        norms = np.linalg.norm(mat, axis=1)
        norms[norms == 0] = 1.0
        self.doc_tf_idf = mat
        self.doc_norms = norms

        embedder = _get_optional_embedder()
        if embedder is not None:
            texts = [f"{it.category}: {it.question} {it.answer[:240]}" for it in self.items]
            emb = embedder.encode(texts, normalize_embeddings=True)
            self.semantic_matrix = np.asarray(emb, dtype=np.float32)

    def search(self, query: str) -> list[tuple[_IndexedFaq, float]]:
        if not self.items or self.doc_tf_idf is None or self.doc_norms is None:
            return []

        q_tokens = _tokenize(query, expand_synonyms=True)
        if not q_tokens:
            return []

        # 1. TF-IDF cosine similarity (vectorized numpy)
        q_vec = np.zeros(len(self.vocab), dtype=np.float32)
        for t in q_tokens:
            idx = self.vocab.get(t)
            if idx is not None:
                q_vec[idx] += self.idf.get(t, 1.0)
        q_norm = float(np.linalg.norm(q_vec)) or 1.0
        cosine_scores = (self.doc_tf_idf @ q_vec) / (self.doc_norms * q_norm)

        # 2. BM25 score + character trigram / fuzzy similarity
        k1, b = 1.5, 0.75
        q_trigs = _trigrams(query)
        q_lower = query.lower().strip()

        semantic_scores = None
        if self.semantic_matrix is not None:
            embedder = _get_optional_embedder()
            if embedder is not None:
                q_emb = np.asarray(
                    embedder.encode([query], normalize_embeddings=True)[0], dtype=np.float32
                )
                semantic_scores = self.semantic_matrix @ q_emb

        scored: list[tuple[_IndexedFaq, float]] = []
        unique_q_tokens = set(q_tokens)
        for idx, item in enumerate(self.items):
            dl = max(1, len(item.doc_tokens))
            bm25 = 0.0
            for term in unique_q_tokens:
                tf = item.doc_tokens.count(term)
                if tf > 0:
                    idf_val = self.idf.get(term, 0.5)
                    bm25 += idf_val * ((tf * (k1 + 1)) / (tf + k1 * (1 - b + b * dl / self.avg_doc_len)))
            bm25_norm = min(1.0, bm25 / max(2.5, len(unique_q_tokens) * 1.6))

            # Trigram Jaccard + SequenceMatcher against question
            union_len = len(q_trigs | item.q_trigrams) or 1
            trigram_sim = len(q_trigs & item.q_trigrams) / union_len
            seq_sim = SequenceMatcher(None, q_lower, item.question.lower()).ratio()
            fuzzy_score = max(trigram_sim, seq_sim * 0.85)

            cos_val = float(cosine_scores[idx])
            if semantic_scores is not None:
                sem_val = max(0.0, float(semantic_scores[idx]))
                combined = 0.45 * sem_val + 0.30 * cos_val + 0.15 * bm25_norm + 0.10 * fuzzy_score
            else:
                combined = 0.48 * cos_val + 0.32 * bm25_norm + 0.20 * fuzzy_score

            scored.append((item, combined))

        scored.sort(key=lambda pair: pair[1], reverse=True)
        return scored


_cached_index: _ChatbotIndex | None = None


def invalidate_chatbot_index() -> None:
    global _cached_index
    _cached_index = None


async def _get_index(db: AsyncSession) -> _ChatbotIndex:
    global _cached_index
    if _cached_index is None:
        rows = list(
            (
                await db.scalars(
                    select(ChatbotFaq)
                    .where(ChatbotFaq.is_active.is_(True))
                    .order_by(ChatbotFaq.sort_order.asc(), ChatbotFaq.id.asc())
                )
            ).all()
        )
        _cached_index = _ChatbotIndex(rows)
    return _cached_index


async def ask_chatbot(db: AsyncSession, message: str) -> ChatbotAskRead:
    cleaned = message.strip()
    lowered = re.sub(r"[^\w\s]", "", cleaned.lower()).strip()

    if lowered in GREETINGS or any(lowered.startswith(g + " ") for g in ("hi", "hello", "hey", "salam")):
        return ChatbotAskRead(
            reply=(
                "Hello! Welcome to NotoLoop. Ask me anything about creating an account, "
                "finding or selling study notes, payments, withdrawals, or platform rules."
            ),
            category="Greeting",
            confidence=1.0,
            links=[
                ChatbotLinkRead(label="Browse Notes", href="/resources"),
                ChatbotLinkRead(label="Sign Up Free", href="/signup"),
            ],
            follow_up_questions=[
                "What is Notoloop?",
                "How do I create an account?",
                "How can I upload my notes?",
            ],
        )

    if lowered in THANKS_WORDS or any(w in lowered.split() for w in ("thanks", "dhonnobad", "thank")):
        return ChatbotAskRead(
            reply="You're very welcome! Let me know if you have any other questions about NotoLoop.",
            category="Greeting",
            confidence=1.0,
            follow_up_questions=[
                "How do I buy a paid note?",
                "When will I receive money from note sales?",
            ],
        )

    index = await _get_index(db)
    results = index.search(cleaned)
    if not results or results[0][1] < 0.16:
        suggestions = [it.question for it, _ in results[:3]] if results else []
        return ChatbotAskRead(
            reply=(
                "I couldn't find an exact match for that in our knowledge base. "
                "Try picking one of the related topics below, or reach out to NotoLoop Support for help."
            ),
            confidence=round(results[0][1], 2) if results else 0.0,
            links=[ChatbotLinkRead(label="Contact Support", href="/contact")],
            follow_up_questions=suggestions,
        )

    best, score = results[0]
    links: list[ChatbotLinkRead] = []
    if best.action_label and best.action_url:
        links.append(ChatbotLinkRead(label=best.action_label, href=best.action_url))

    # Pick up to 3 related follow-up questions (prefer same category, excluding matched item)
    same_cat = [
        it.question
        for it, _ in results[1:8]
        if it.id != best.id and it.category == best.category
    ]
    other_top = [it.question for it, _ in results[1:5] if it.id != best.id]
    follow_ups = (same_cat + [q for q in other_top if q not in same_cat])[:3]

    return ChatbotAskRead(
        reply=best.answer,
        matched_code=best.code,
        category=best.category,
        confidence=round(min(1.0, score), 2),
        links=links,
        follow_up_questions=follow_ups,
    )
