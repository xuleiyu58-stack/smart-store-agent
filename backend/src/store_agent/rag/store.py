"""Chroma persistent vector store + Chinese-aware BM25 hybrid retrieval for store policies."""

from __future__ import annotations

import hashlib
import math
import re
import threading
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import chromadb
from sqlalchemy import select
from sqlalchemy.orm import Session

from store_agent.db.models import Policy

EMBEDDING_DIM = 512

_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
_ALNUM_RE = re.compile(r"[a-z0-9]+(?:[-+][a-z0-9]+)*", re.IGNORECASE)
_POLICY_CODE_RE = re.compile(r"pol-\d+", re.IGNORECASE)

# Common Chinese functional chars excluded from unigram hashing to suppress false positives
_ZH_STOPCHARS = frozenset(
    "的了是在吗呢吧啊呀哦嗯请您我你他她它这那和与或能不可有没还多么怎什给帮把被就都也又很更太最要会到去来买里店面"
)

_ZH_STOPBIGRAMS = frozenset(
    {
        "门店",
        "店里",
        "手机",
        "支持",
        "请问",
        "可以",
        "不能",
        "能不",
        "怎么",
        "什么",
        "多少",
        "还有",
        "有没有",
        "能否",
        "是否",
        "现在",
        "目前",
        "今天",
        "你们",
        "这里",
        "怎么",
        "一下",
        "帮忙",
        "申请",
        "办理",
    }
)


def normalize_zh_text(text: str) -> str:
    """Standardize common Chinese retail variants before tokenization."""
    t = text.strip().lower()
    replacements = [
        ("双11", "双十一"),
        ("双 11", "双十一"),
        ("七天", "7天"),
        ("七日", "7天"),
        ("7日", "7天"),
        ("十五天", "15天"),
        ("十五日", "15天"),
        ("15日", "15天"),
        ("三天", "3天"),
        ("三日", "3天"),
        ("3日", "3天"),
        ("碎屏保", "碎屏险碎屏保"),
        ("碎屏险", "碎屏险碎屏保"),
    ]
    for src, dst in replacements:
        if src in t:
            t = t.replace(src, dst)
    return t


def extract_features(text: str) -> list[tuple[str, float]]:
    """Extract weighted Chinese n-grams + alphanumeric tokens for hashing embeddings."""
    norm = normalize_zh_text(text)
    features: list[tuple[str, float]] = []

    for tok in _ALNUM_RE.findall(norm):
        weight = 3.0 if _POLICY_CODE_RE.fullmatch(tok) else 2.2
        features.append((f"a:{tok}", weight))

    for run in _CJK_RE.findall(norm):
        n = len(run)
        if n == 1:
            if run not in _ZH_STOPCHARS:
                features.append((f"u:{run}", 0.5))
            continue

        for i in range(n - 1):
            bg = run[i : i + 2]
            w = 0.25 if bg in _ZH_STOPBIGRAMS else 1.6
            features.append((f"b:{bg}", w))

        for i in range(n - 2):
            tg = run[i : i + 3]
            features.append((f"t:{tg}", 2.2))

        for ch in run:
            if ch not in _ZH_STOPCHARS:
                features.append((f"u:{ch}", 0.3))

    return features


def extract_bm25_tokens(text: str) -> list[str]:
    """Extract crisp discriminative tokens (alphanumeric + meaningful CJK bigrams/trigrams)."""
    norm = normalize_zh_text(text)
    tokens: list[str] = []

    for tok in _ALNUM_RE.findall(norm):
        tokens.append(tok)

    for run in _CJK_RE.findall(norm):
        n = len(run)
        if n == 1 and run not in _ZH_STOPCHARS:
            tokens.append(run)
            continue
        for i in range(n - 1):
            bg = run[i : i + 2]
            if bg not in _ZH_STOPBIGRAMS:
                tokens.append(bg)
        for i in range(n - 2):
            tokens.append(run[i : i + 3])

    return tokens


def embed_text(text: str, dim: int = EMBEDDING_DIM) -> list[float]:
    """Deterministic local feature-hashing embedding (L2-normalized, zero external download)."""
    vec = [0.0] * dim
    features = extract_features(text)
    if not features:
        vec[0] = 1.0
        return vec

    counts: dict[str, float] = {}
    for feat, weight in features:
        counts[feat] = counts.get(feat, 0.0) + weight

    for feat, raw_w in counts.items():
        # Sublinear TF damping so long docs don't drown out distinct keywords
        w = (1.0 + math.log(raw_w)) if raw_w > 1.0 else raw_w
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        val = int.from_bytes(digest, "little")
        idx = val % dim
        sign = 1.0 if ((val >> 63) & 1) == 0 else -1.0
        vec[idx] += sign * w

    norm = math.sqrt(sum(x * x for x in vec))
    if norm == 0.0:
        vec[0] = 1.0
        return vec
    return [x / norm for x in vec]


@dataclass(slots=True)
class IndexedPolicyDoc:
    policy_id: int
    policy_code: str
    title: str
    content: str
    effective_from: date
    expires_at: date | None
    is_active: bool
    title_tokens: list[str]
    all_tokens: list[str]
    token_counts: Counter[str]


@dataclass(slots=True)
class RetrievedPolicy:
    policy_id: int
    policy_code: str
    title: str
    content: str
    effective_from: date
    expires_at: date | None
    is_active: bool
    score: float
    vector_score: float
    bm25_score: float


class PolicyRAGStore:
    """Chroma PersistentClient vector store + BM25 hybrid retriever over `policies` table."""

    COLLECTION_NAME = "store_policies"

    def __init__(self, persist_dir: Path | None = None, *, ephemeral: bool = False) -> None:
        self._lock = threading.RLock()
        if ephemeral or persist_dir is None:
            self._client = chromadb.EphemeralClient()
        else:
            persist_dir.mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=str(persist_dir))

        self._collection = self._client.get_or_create_collection(
            name=self.COLLECTION_NAME,
            metadata={"hnsw:space": "cosine"},
        )
        self._docs: dict[str, IndexedPolicyDoc] = {}
        self._doc_freq: Counter[str] = Counter()
        self._avg_doc_len: float = 1.0

    def rebuild_from_session(self, session: Session) -> int:
        """Reload all policies from SQLAlchemy and atomically sync Chroma + BM25 index."""
        rows = list(session.scalars(select(Policy).order_by(Policy.id.asc())).all())
        return self.rebuild_from_policies(rows)

    def rebuild_from_policies(self, policies: list[Policy]) -> int:
        with self._lock:
            # Reuse the same collection UUID (upsert + delete removed IDs) so concurrent
            # processes sharing PersistentClient never hit stale collection UUID errors.
            self._collection = self._client.get_or_create_collection(
                name=self.COLLECTION_NAME,
                metadata={"hnsw:space": "cosine"},
            )
            try:
                existing_ids = set((self._collection.get(include=[]).get("ids")) or [])
            except Exception:
                self._collection = self._client.get_or_create_collection(
                    name=self.COLLECTION_NAME,
                    metadata={"hnsw:space": "cosine"},
                )
                existing_ids = set()

            self._docs.clear()
            self._doc_freq.clear()

            ids: list[str] = []
            documents: list[str] = []
            embeddings: list[list[float]] = []
            metadatas: list[dict] = []

            total_len = 0
            for p in policies:
                if not p.is_active:
                    continue
                # Emphasize title twice in indexed text for stronger topic alignment
                full_text = f"{p.policy_code} {p.title} {p.title}\n{p.content}"
                title_toks = extract_bm25_tokens(f"{p.policy_code} {p.title}")
                body_toks = extract_bm25_tokens(p.content)
                all_toks = title_toks * 2 + body_toks
                tok_counts = Counter(all_toks)

                doc = IndexedPolicyDoc(
                    policy_id=p.id,
                    policy_code=p.policy_code,
                    title=p.title,
                    content=p.content,
                    effective_from=p.effective_from,
                    expires_at=p.expires_at,
                    is_active=p.is_active,
                    title_tokens=title_toks,
                    all_tokens=all_toks,
                    token_counts=tok_counts,
                )
                self._docs[p.policy_code] = doc
                total_len += len(all_toks)
                for unique_tok in tok_counts:
                    self._doc_freq[unique_tok] += 1

                ids.append(p.policy_code)
                documents.append(full_text)
                embeddings.append(embed_text(full_text))
                metadatas.append(
                    {
                        "policy_id": p.id,
                        "policy_code": p.policy_code,
                        "title": p.title,
                        "effective_from": p.effective_from.isoformat(),
                        "expires_at": p.expires_at.isoformat() if p.expires_at else "",
                        "is_active": bool(p.is_active),
                    }
                )

            self._avg_doc_len = max(1.0, total_len / max(1, len(self._docs)))

            stale_ids = sorted(existing_ids - set(ids))
            if stale_ids:
                self._collection.delete(ids=stale_ids)

            if ids:
                self._collection.upsert(
                    ids=ids,
                    documents=documents,
                    embeddings=embeddings,
                    metadatas=metadatas,
                )
            return len(ids)

    def _compute_bm25_and_coverage(
        self, query_tokens: list[str], doc: IndexedPolicyDoc
    ) -> tuple[float, float]:
        if not query_tokens or not self._docs:
            return 0.0, 0.0

        n_docs = len(self._docs)
        k1 = 1.5
        b = 0.75
        dl = max(1, len(doc.all_tokens))

        raw_bm25 = 0.0
        unique_q = list(dict.fromkeys(query_tokens))
        matched_q = 0
        title_token_set = set(doc.title_tokens)
        title_hits = 0

        for tok in unique_q:
            tf = doc.token_counts.get(tok, 0)
            if tf <= 0:
                continue
            matched_q += 1
            if tok in title_token_set:
                title_hits += 1
            df = self._doc_freq.get(tok, 0)
            idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
            denom = tf + k1 * (1.0 - b + b * (dl / self._avg_doc_len))
            raw_bm25 += idf * (tf * (k1 + 1.0)) / denom

        # Normalize BM25 smoothly to [0, 1] via saturation + query coverage
        bm25_norm = 1.0 - math.exp(-raw_bm25 / 3.8) if raw_bm25 > 0 else 0.0
        coverage = matched_q / max(1, len(unique_q))
        title_bonus = min(0.18, title_hits * 0.06)
        lexical_score = min(1.0, 0.60 * bm25_norm + 0.40 * coverage + title_bonus)
        return lexical_score, coverage

    def search(self, query: str, top_k: int = 4) -> list[RetrievedPolicy]:
        """Run Chroma cosine vector search + BM25 lexical fusion over active policies."""
        with self._lock:
            if not self._docs:
                return []

            n_results = min(max(top_k * 2, 6), len(self._docs))
            query_vec = embed_text(query)
            try:
                res = self._collection.query(
                    query_embeddings=[query_vec],
                    n_results=n_results,
                    include=["distances"],
                )
            except Exception:
                # Self-heal if external process recreated the Chroma collection handle
                self._collection = self._client.get_or_create_collection(
                    name=self.COLLECTION_NAME,
                    metadata={"hnsw:space": "cosine"},
                )
                res = self._collection.query(
                    query_embeddings=[query_vec],
                    n_results=n_results,
                    include=["distances"],
                )

            vector_scores: dict[str, float] = {}
            ids_list = res.get("ids") or [[]]
            dist_list = res.get("distances") or [[]]
            for code, dist in zip(ids_list[0], dist_list[0]):
                vector_scores[code] = max(0.0, min(1.0, 1.0 - float(dist)))

            query_tokens = extract_bm25_tokens(query)
            explicit_codes = {m.upper() for m in _POLICY_CODE_RE.findall(query)}

            scored: list[RetrievedPolicy] = []
            for code, doc in self._docs.items():
                vec_s = vector_scores.get(code, 0.0)
                lex_s, _cov = self._compute_bm25_and_coverage(query_tokens, doc)

                if code.upper() in explicit_codes:
                    hybrid = 0.98
                else:
                    # Hybrid fusion: require lexical/vector agreement so stray hits stay low
                    hybrid = 0.45 * vec_s + 0.55 * lex_s
                    if lex_s < 0.08:
                        hybrid *= 0.45

                scored.append(
                    RetrievedPolicy(
                        policy_id=doc.policy_id,
                        policy_code=doc.policy_code,
                        title=doc.title,
                        content=doc.content,
                        effective_from=doc.effective_from,
                        expires_at=doc.expires_at,
                        is_active=doc.is_active,
                        score=round(min(1.0, hybrid), 4),
                        vector_score=round(vec_s, 4),
                        bm25_score=round(lex_s, 4),
                    )
                )

            scored.sort(key=lambda item: item.score, reverse=True)
            return scored[:top_k]
