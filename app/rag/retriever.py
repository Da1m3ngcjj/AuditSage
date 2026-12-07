from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from typing import Any, Iterable

from app.db import Database
from app.rag.corpus import citation_label


STOPWORDS = {"的", "了", "和", "与", "及", "或", "在", "对", "为", "是", "有", "应", "应当", "如何", "什么", "哪些", "哪个", "是否", "可以", "需要"}


def tokenize(text: str) -> list[str]:
    text = text.lower()
    tokens: list[str] = []
    for part in re.findall(r"[\u4e00-\u9fff]+|[a-z0-9_]+", text):
        if re.fullmatch(r"[a-z0-9_]+", part):
            if part not in STOPWORDS:
                tokens.append(part)
            continue
        chars = [char for char in part if char not in STOPWORDS]
        tokens.extend(chars)
        tokens.extend("".join(chars[index:index + 2]) for index in range(len(chars) - 1))
    return tokens


def _hash_vector(text: str, dimensions: int = 512) -> list[float]:
    vector = [0.0] * dimensions
    for token in tokenize(text):
        digest = hashlib.md5(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % dimensions
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vector[index] += sign
    norm = math.sqrt(sum(value * value for value in vector))
    if norm:
        vector = [value / norm for value in vector]
    return vector


@dataclass
class SearchHit:
    chunk: dict[str, Any]
    score: float
    bm25: float
    vector: float

    @property
    def citation(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk["chunk_id"],
            "standard_id": self.chunk["standard_id"],
            "title": self.chunk["title"],
            "version": self.chunk["version"],
            "article": self.chunk["article"],
            "excerpt": self.chunk["text"],
            "source_url": self.chunk["source_url"],
            "effective_date": self.chunk["effective_date"],
            "label": citation_label(self.chunk),
        }


class HybridRetriever:
    def __init__(self, db: Database, threshold: float = 0.16):
        self.db = db
        self.threshold = threshold
        self.chunks = db.fetchall("SELECT * FROM standards_chunks ORDER BY chunk_id")
        self.tokenized = [tokenize(f"{chunk['title']} {chunk['chapter']} {chunk['article']} {chunk['text']}") for chunk in self.chunks]
        self.doc_vectors = [_hash_vector(f"{chunk['title']} {chunk['text']}") for chunk in self.chunks]
        self.avgdl = sum(len(tokens) for tokens in self.tokenized) / max(len(self.tokenized), 1)
        self.df: dict[str, int] = {}
        for tokens in self.tokenized:
            for token in set(tokens):
                self.df[token] = self.df.get(token, 0) + 1

    def _bm25(self, query_tokens: list[str], index: int) -> float:
        tokens = self.tokenized[index]
        length = len(tokens)
        if not length:
            return 0.0
        frequencies: dict[str, int] = {}
        for token in tokens:
            frequencies[token] = frequencies.get(token, 0) + 1
        score = 0.0
        total_docs = len(self.chunks)
        k1, b = 1.5, 0.75
        for token in query_tokens:
            frequency = frequencies.get(token, 0)
            if not frequency:
                continue
            doc_frequency = self.df.get(token, 0)
            idf = math.log(1 + (total_docs - doc_frequency + 0.5) / (doc_frequency + 0.5))
            denominator = frequency + k1 * (1 - b + b * length / self.avgdl)
            score += idf * frequency * (k1 + 1) / denominator
        return score

    @staticmethod
    def _cosine(left: list[float], right: list[float]) -> float:
        return sum(a * b for a, b in zip(left, right))

    def search(self, query: str, top_k: int = 5, include_below_threshold: bool = False) -> list[SearchHit]:
        query_tokens = tokenize(query)
        if not query_tokens or not self.chunks:
            return []
        query_vector = _hash_vector(query)
        raw_bm25 = [self._bm25(query_tokens, index) for index in range(len(self.chunks))]
        max_bm25 = max(raw_bm25) or 1.0
        hits = []
        for index, chunk in enumerate(self.chunks):
            bm25 = raw_bm25[index] / max_bm25
            vector = max(self._cosine(query_vector, self.doc_vectors[index]), 0.0)
            score = 0.7 * bm25 + 0.3 * vector
            score *= 1.12 if str(chunk.get("standard_id", "")).startswith("CSA") else 0.92
            hits.append(SearchHit(chunk=chunk, score=score, bm25=bm25, vector=vector))
        hits.sort(key=lambda item: (-item.score, item.chunk["chunk_id"]))
        if not include_below_threshold:
            hits = [hit for hit in hits if hit.score >= self.threshold]
        return hits[:top_k]


def retrieve(db: Database, query: str, top_k: int = 5, include_below_threshold: bool = False) -> list[dict[str, Any]]:
    retriever = HybridRetriever(db)
    return [
        {
            "chunk_id": hit.chunk["chunk_id"],
            "standard_id": hit.chunk["standard_id"],
            "title": hit.chunk["title"],
            "version": hit.chunk["version"],
            "article": hit.chunk["article"],
            "excerpt": hit.chunk["text"],
            "source_url": hit.chunk["source_url"],
            "effective_date": hit.chunk["effective_date"],
            "score": round(hit.score, 4),
            "label": citation_label(hit.chunk),
        }
        for hit in retriever.search(query, top_k=top_k, include_below_threshold=include_below_threshold)
    ]


def citation_exists(db: Database, chunk_id: str) -> bool:
    return db.fetchone("SELECT 1 AS ok FROM standards_chunks WHERE chunk_id = ?", (chunk_id,)) is not None


SUPPORTED_TOPIC_TERMS = (
    "银行函证", "函证", "银行存款", "银行账户", "未回函", "回函差异",
    "审计工作底稿", "工作底稿", "底稿",
    "审计证据", "审计程序", "重要性", "重大错报风险", "风险评估", "风险识别",
    "审计抽样", "抽样", "业务合并", "企业合并", "关联方", "持续经营",
    "期后事项", "会计估计", "存货", "盘点", "监督盘点", "审计计划",
)


def query_supported(query: str) -> bool:
    return any(term in query for term in SUPPORTED_TOPIC_TERMS)
