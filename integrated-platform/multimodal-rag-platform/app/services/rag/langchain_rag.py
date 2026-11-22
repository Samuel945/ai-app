from __future__ import annotations

import math
import os
import re
import json
import uuid
import hashlib
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[3]
load_dotenv(ROOT_DIR / ".env", override=False)

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import StrOutputParser
from langchain_core.runnables import RunnableLambda, RunnablePassthrough
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_openai import ChatOpenAI

try:
    from langchain_chroma import Chroma
except Exception:
    from langchain_community.vectorstores import Chroma

# 可选依赖：BM25 / 分词 / Rerank
try:
    import jieba
except Exception:
    jieba = None

try:
    from rank_bm25 import BM25Okapi
except Exception:
    BM25Okapi = None

try:
    from sentence_transformers import CrossEncoder
except Exception:
    CrossEncoder = None

from app.services.rag.file_ingest import extract_text_from_file, truncate_text

try:
    from app.services.kg import KGStore
except Exception:
    KGStore = None

def _env(*names: str, default: str = "") -> str:
    """
    按顺序读取多个环境变量名，返回第一个非空值。
    """
    for name in names:
        value = os.getenv(name)
        if value is not None and str(value).strip():
            return str(value).strip()
    return default

def _env_int(*names: str, default: int) -> int:
    for name in names:
        value = os.getenv(name)
        if value is not None and str(value).strip():
            try:
                return int(str(value).strip())
            except ValueError:
                continue
    return default

class LocalHashEmbeddings(Embeddings):
    """
    零下载、零外部模型依赖的本地 Embedding。
    通过 token hash 映射到固定维度向量。
    """

    def __init__(self, dim: int = 1024):
        self.dim = dim

    def _tokenize(self, text: str) -> List[str]:
        text = str(text or "").lower()
        return re.findall(r"[\w\u4e00-\u9fff]+", text)

    def _embed(self, text: str) -> List[float]:
        vec = [0.0] * self.dim
        tokens = self._tokenize(text)

        for tok in tokens:
            h = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16)
            idx = h % self.dim
            sign = 1.0 if ((h >> 8) & 1) else -1.0
            vec[idx] += sign

        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> List[float]:
        return self._embed(text)

class LangChainRAGEngine:
    """
    离线可用版：
    - VectorStore: Chroma
    - BM25: rank_bm25
    - Rerank: sentence_transformers.CrossEncoder
    - Embedding: 本地 hash embedding
    """

    def __init__(
        self,
        persist_dir: Optional[str] = None,
        collection_name: str = "rag_docs",
        top_k: Optional[int] = None,
        kg_triples_path: Optional[str] = None,
        kg_store: Optional[Any] = None,
    ):
        self.persist_dir = persist_dir or _env("RAG_DB_DIR", default=".kode/chroma_rag")
        self.collection_name = _env("RAG_COLLECTION_NAME", default=collection_name)
        self.top_k = top_k if top_k is not None else _env_int("TOP_K", default=5)

        self.persist_path = Path(self.persist_dir)
        if not self.persist_path.is_absolute():
            self.persist_path = ROOT_DIR / self.persist_path
        self.persist_dir = str(self.persist_path)
        self.persist_path.mkdir(parents=True, exist_ok=True)

        self.chunk_cache_path = self.persist_path / "chunks_cache.jsonl"

        self.embeddings = LocalHashEmbeddings(
            dim=_env_int("EMBED_DIM", "EMBEDDING_DIM", default=1024)
        )

        self.vectorstore = Chroma(
            collection_name=self.collection_name,
            persist_directory=self.persist_dir,
            embedding_function=self.embeddings,
        )

        self.splitter = RecursiveCharacterTextSplitter(
            chunk_size=_env_int("CHUNK_SIZE", default=800),
            chunk_overlap=_env_int("CHUNK_OVERLAP", default=120),
            separators=["\n\n", "\n", "。", "！", "？", "；", " ", ""],
        )

        self.all_chunks: List[Document] = []
        self.bm25 = None
        self.bm25_tokens: List[List[str]] = []

        self.reranker_model_name = _env(
            "RERANKER_MODEL",
            default="BAAI/bge-reranker-base",
        )
        # 相对路径兜底：按项目根目录解析，避免随启动工作目录变化而找不到本地模型
        _rm_path = Path(self.reranker_model_name)
        if not _rm_path.is_absolute():
            _rm_candidate = ROOT_DIR / _rm_path
            if _rm_candidate.exists():
                self.reranker_model_name = str(_rm_candidate)
        self.reranker = None
        self.reranker_init_error = ""

        self.llm_base_url = ""
        self.llm_api_key = ""
        self.llm_model = "deepseek-chat"
        self.llm: Optional[Any] = None
        self.llm_ready = False
        self.llm_init_error = ""
        self._init_llm()

        # 知识图谱（可选）：未提供 triples 文件时静默跳过，不阻断启动
        self.kg_store = kg_store
        self.kg_error = ""
        if self.kg_store is None and KGStore is not None:
            kg_path = kg_triples_path or _env(
                "KG_TRIPLES_PATH", default="data/knowhub/kg/triples.json"
            )
            try:
                if Path(kg_path).exists():
                    self.kg_store = KGStore(kg_path)
                else:
                    self.kg_error = f"图谱三元组文件不存在：{kg_path}"
            except Exception as e:
                self.kg_store = None
                self.kg_error = f"{type(e).__name__}: {e}"

        self.prompt = ChatPromptTemplate.from_messages(
            [
                (
                    "system",
                    "你是一个严谨的 RAG 问答助手。"
                    "只能基于给定上下文回答，不要编造。"
                    "如果上下文不足以回答，就明确说明缺少什么信息。"
                    "回答要求：先结论，再依据，最后补充说明。",
                ),
                (
                    "user",
                    "问题：{input}\n\n"
                    "请仅依据以下上下文回答：\n"
                    "<context>\n{context}\n</context>",
                ),
            ]
        )

        self._load_cached_chunks()
        self._rebuild_bm25()
        self._init_reranker()

    def _init_llm(self) -> None:
        """按当前环境变量初始化或重建大模型客户端，不重新加载检索模型。"""
        self.llm_base_url = _env("LLM_BASE_URL", "DEEPSEEK_BASE_URL")
        self.llm_api_key = _env("LLM_API_KEY", "DEEPSEEK_API_KEY")
        self.llm_model = _env("LLM_MODEL", "DEEPSEEK_MODEL", default="deepseek-chat")

        self.llm = None
        self.llm_ready = False
        self.llm_init_error = ""

        if self.llm_base_url and self.llm_api_key:
            try:
                self.llm = ChatOpenAI(
                    model=self.llm_model,
                    base_url=self.llm_base_url,
                    api_key=self.llm_api_key,
                    temperature=0,
                )
                self.llm_ready = True
            except Exception as e:
                self.llm = None
                self.llm_ready = False
                self.llm_init_error = f"{type(e).__name__}: {e}"
        else:
            self.llm_init_error = "未配置 LLM_BASE_URL/LLM_API_KEY，使用离线抽取式回答"

    def reload_llm(self) -> Dict[str, Any]:
        """从 .env 重新读取 LLM 配置，供本地启动中心快速切换 API。"""
        load_dotenv(ROOT_DIR / ".env", override=True)
        self._init_llm()
        return {
            "llm_ready": self.llm_ready,
            "llm_model": self.llm_model,
            "llm_base_url": self.llm_base_url,
            "api_key_configured": bool(self.llm_api_key),
            "llm_error": self.llm_init_error,
        }

    # =========================
    # 初始化 / 持久化
    # =========================
    def _init_reranker(self) -> None:
        if CrossEncoder is None:
            self.reranker = None
            self.reranker_init_error = "sentence_transformers / CrossEncoder 导入失败"
            return

        try:
            self.reranker = CrossEncoder(self.reranker_model_name)
            self.reranker_init_error = ""
        except Exception as e:
            self.reranker = None
            self.reranker_init_error = f"{type(e).__name__}: {e}"

    def _persist_vectorstore(self) -> None:
        persist_fn = getattr(self.vectorstore, "persist", None)
        if callable(persist_fn):
            try:
                persist_fn()
            except Exception:
                pass

    def _append_chunk_cache(self, docs: List[Document]) -> None:
        if not docs:
            return

        with open(self.chunk_cache_path, "a", encoding="utf-8") as f:
            for d in docs:
                payload = {
                    "page_content": d.page_content,
                    "metadata": d.metadata or {},
                }
                f.write(json.dumps(payload, ensure_ascii=False) + "\n")

    def _load_cached_chunks(self) -> None:
        docs: List[Document] = []

        # 1) 优先从本地缓存恢复
        if self.chunk_cache_path.exists():
            try:
                with open(self.chunk_cache_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            obj = json.loads(line)
                            text = str(obj.get("page_content", "") or "")
                            meta = obj.get("metadata", {}) or {}
                            if text:
                                docs.append(Document(page_content=text, metadata=meta))
                        except Exception:
                            continue
            except Exception:
                docs = []

        # 2) 缓存不存在或为空，则尝试从 vectorstore 恢复
        if not docs:
            try:
                collection = getattr(self.vectorstore, "_collection", None)
                if collection is not None and hasattr(collection, "get"):
                    data = collection.get(include=["documents", "metadatas"])
                    documents = data.get("documents") or []
                    metadatas = data.get("metadatas") or []

                    for text, meta in zip(documents, metadatas):
                        if text:
                            docs.append(
                                Document(
                                    page_content=str(text),
                                    metadata=meta or {},
                                )
                            )
            except Exception:
                docs = []

        self.all_chunks = docs

    def _rebuild_bm25(self) -> None:
        if BM25Okapi is None:
            self.bm25 = None
            self.bm25_tokens = []
            return

        if not self.all_chunks:
            self.bm25 = None
            self.bm25_tokens = []
            return

        self.bm25_tokens = [self._tokenize_for_bm25(doc.page_content) for doc in self.all_chunks]

        if not any(self.bm25_tokens):
            self.bm25 = None
            return

        try:
            self.bm25 = BM25Okapi(self.bm25_tokens)
        except Exception:
            self.bm25 = None

    # =========================
    # Token / Score / Key
    # =========================
    def _tokenize_for_bm25(self, text: str) -> List[str]:
        """
        中文优先用 jieba 分词；没有 jieba 时降级为简单正则切分。
        """
        text = str(text or "").strip().lower()
        if not text:
            return []

        if jieba is not None:
            tokens = [t.strip().lower() for t in jieba.lcut(text) if t.strip()]
        else:
            tokens = re.findall(r"[\w\u4e00-\u9fff]+", text)

        tokens = [t for t in tokens if t and not t.isspace()]
        return tokens

    def _doc_key(self, doc: Document) -> str:
        meta = doc.metadata or {}
        if meta.get("chunk_id"):
            return str(meta["chunk_id"])

        source_path = str(meta.get("source_path", ""))
        chunk_index = str(meta.get("chunk_index", ""))
        content_hash = hashlib.sha1(doc.page_content.encode("utf-8")).hexdigest()[:16]
        return f"{source_path}::{chunk_index}::{content_hash}"

    def _normalize_scores(self, scores: List[float]) -> List[float]:
        if not scores:
            return []
        mx = max(scores)
        mn = min(scores)
        if mx == mn:
            return [1.0 for _ in scores]
        return [(s - mn) / (mx - mn) for s in scores]

    def _cosine_similarity(self, a: List[float], b: List[float]) -> float:
        if not a or not b:
            return 0.0
        n = min(len(a), len(b))
        dot = sum(a[i] * b[i] for i in range(n))
        na = math.sqrt(sum(x * x for x in a)) or 1.0
        nb = math.sqrt(sum(x * x for x in b)) or 1.0
        return dot / (na * nb)

    def _token_overlap_fallback(self, query_tokens: List[str], doc_tokens: List[str]) -> float:
        """
        当 BM25 原始分数全 0 时，使用 token 重叠兜底，确保有可读的数值。
        """
        if not query_tokens or not doc_tokens:
            return 0.0
        q = set(query_tokens)
        d = set(doc_tokens)
        overlap = len(q & d)
        if overlap <= 0:
            return 0.0
        return overlap / max(1, len(q))

    def _vector_search_candidates(self, query: str, k: int) -> List[Tuple[Document, float]]:
        """
        返回向量候选：(doc, score)
        这里不直接依赖 Chroma 的 relevance score，而是对候选文档显式计算 cosine similarity，
        这样前端能看到稳定的数值。
        """
        if k <= 0:
            return []

        try:
            # 先拿一批候选文档，再做显式相似度打分
            if hasattr(self.vectorstore, "similarity_search"):
                docs = self.vectorstore.similarity_search(query, k=max(k * 4, 20))
            else:
                docs = self.all_chunks[: max(k * 4, 20)]
        except Exception:
            docs = self.all_chunks[: max(k * 4, 20)]

        if not docs:
            return []

        query_vec = self.embeddings.embed_query(query)
        query_tokens = self._tokenize_for_bm25(query)

        scored: List[Tuple[Document, float]] = []
        for doc in docs:
            doc_vec = self.embeddings.embed_query(doc.page_content)
            cos = self._cosine_similarity(query_vec, doc_vec)

            # 保证显示更稳定，且不会长期全 0
            score = max(0.0, cos)

            # 如果 cosine 太低，但 token 有明显交集，给一个小的兜底分
            if score <= 0.0:
                doc_tokens = self._tokenize_for_bm25(doc.page_content)
                overlap = self._token_overlap_fallback(query_tokens, doc_tokens)
                if overlap > 0:
                    score = min(0.999, 0.05 + overlap * 0.15)

            scored.append((doc, float(score)))

        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:k]

    def _bm25_search_candidates(self, query: str, k: int) -> List[Tuple[Document, float]]:
        """
        返回 BM25 候选：(doc, score)
        这里也显式做兜底：如果原始 BM25 全 0，则用 token 重叠分补充一个小分值。
        """
        if k <= 0 or self.bm25 is None or not self.all_chunks:
            return []

        query_tokens = self._tokenize_for_bm25(query)
        if not query_tokens:
            return []

        try:
            scores = self.bm25.get_scores(query_tokens)
            scores = [float(s) for s in scores]

            # 如果原始分数全是 0，则用 token overlap 兜底
            if max(scores) <= 0.0:
                fallback_scores = []
                for doc in self.all_chunks:
                    doc_tokens = self._tokenize_for_bm25(doc.page_content)
                    overlap = self._token_overlap_fallback(query_tokens, doc_tokens)
                    fallback_scores.append(float(overlap))
                scores = fallback_scores

            idxs = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:k]
            return [(self.all_chunks[i], float(scores[i])) for i in idxs]
        except Exception:
            return []

    def _rerank_candidates(
        self,
        query: str,
        candidates: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """
        对候选做 rerank。
        优先用 CrossEncoder；失败则用 BM25 + Vector 融合。
        """
        if not candidates:
            return []

        bm25_scores = [float(x.get("bm25_score", 0.0)) for x in candidates]
        vector_scores = [float(x.get("vector_score", 0.0)) for x in candidates]

        bm25_norm = self._normalize_scores(bm25_scores)
        vector_norm = self._normalize_scores(vector_scores)

        for i, item in enumerate(candidates):
            item["bm25_norm"] = bm25_norm[i] if i < len(bm25_norm) else 0.0
            item["vector_norm"] = vector_norm[i] if i < len(vector_norm) else 0.0

        # 1) 有 reranker
        if self.reranker is not None:
            try:
                pairs = [(query, item["doc"].page_content) for item in candidates]
                rerank_scores = self.reranker.predict(pairs)
                rerank_scores = [float(x) for x in rerank_scores]

                rerank_norm = self._normalize_scores(rerank_scores)
                for i, item in enumerate(candidates):
                    item["rerank_score"] = rerank_scores[i]
                    item["rerank_norm"] = rerank_norm[i] if i < len(rerank_norm) else 0.0
                    item["final_score"] = (
                        0.15 * item["bm25_norm"]
                        + 0.15 * item["vector_norm"]
                        + 0.70 * item["rerank_norm"]
                    )

                candidates.sort(key=lambda x: x["final_score"], reverse=True)
                return candidates
            except Exception as e:
                self.reranker_init_error = f"rerank_runtime_error: {type(e).__name__}: {e}"

        # 2) 没有 reranker：BM25 + 向量融合
        for item in candidates:
            item["rerank_score"] = None
            item["rerank_norm"] = 0.0
            item["final_score"] = 0.5 * item["bm25_norm"] + 0.5 * item["vector_norm"]

        candidates.sort(key=lambda x: x["final_score"], reverse=True)
        return candidates

    def _hybrid_retrieve(self, query: str, top_k: int) -> List[Dict[str, Any]]:
        """
        混合召回：
        - BM25 召回
        - 向量召回
        - 去重
        - rerank
        """
        query = str(query or "").strip()
        if not query:
            return []

        bm25_k = max(top_k * 4, 10)
        vector_k = max(top_k * 4, 10)

        bm25_candidates = self._bm25_search_candidates(query, bm25_k)
        vector_candidates = self._vector_search_candidates(query, vector_k)

        merged: Dict[str, Dict[str, Any]] = {}

        def ensure_item(doc: Document) -> Dict[str, Any]:
            key = self._doc_key(doc)
            if key not in merged:
                meta = doc.metadata or {}
                merged[key] = {
                    "key": key,
                    "doc": doc,
                    "source_path": meta.get("source_path", ""),
                    "file_name": meta.get("file_name", ""),
                    "file_type": meta.get("file_type", ""),
                    "chunk_id": meta.get("chunk_id", key),
                    "metadata": meta,
                    "bm25_score": 0.0,
                    "vector_score": 0.0,
                }
            return merged[key]

        for doc, score in bm25_candidates:
            item = ensure_item(doc)
            item["bm25_score"] = max(item["bm25_score"], float(score))

        for doc, score in vector_candidates:
            item = ensure_item(doc)
            item["vector_score"] = max(item["vector_score"], float(score))

        candidates = list(merged.values())
        candidates = self._rerank_candidates(query, candidates)

        return candidates[:top_k]

    def _format_docs(self, docs) -> str:
        """
        把检索到的 Document 列表格式化成上下文字符串
        """
        if not docs:
            return ""

        parts = []
        for d in docs:
            file_name = d.metadata.get("file_name", "")
            file_type = d.metadata.get("file_type", "")
            source_path = d.metadata.get("source_path", "")

            parts.append(
                "\n".join(
                    [
                        f"来源文件: {file_name}",
                        f"文件类型: {file_type}",
                        f"原始路径: {source_path}",
                        f"内容:\n{d.page_content}",
                    ]
                )
            )

        return "\n\n".join(parts)

    def _extractive_answer(self, query: str, docs: List[Document]) -> str:
        """离线抽取式回答：按查询词与句子的重叠度挑出 Top 句子拼接，不调用大模型。"""
        if not docs:
            return "未检索到相关文档片段，暂时无法基于知识库回答。"

        q_tokens = set(self._tokenize_for_bm25(query))
        scored: List[Tuple[int, str, str]] = []
        for doc in docs:
            file_name = doc.metadata.get("file_name", "")
            sentences = re.split(r"[。！？\n]", doc.page_content)
            for sent in sentences:
                sent = sent.strip()
                if len(sent) < 8:
                    continue
                s_tokens = set(self._tokenize_for_bm25(sent))
                overlap = len(q_tokens & s_tokens)
                scored.append((overlap, sent, file_name))

        if not scored:
            return truncate_text(docs[0].page_content, 300)

        scored.sort(key=lambda x: x[0], reverse=True)
        top_sentences = [s for _, s, _ in scored[:3] if s]
        return "（离线抽取式回答，未调用大模型）" + " ".join(top_sentences)

    def _kg_payload(self, query: str) -> Dict[str, Any]:
        if self.kg_store is None:
            return {"enabled": False, "entities": [], "context": "", "neighbors": [], "documents": []}
        entities = self.kg_store.match_entities(query)
        neighbors = [self.kg_store.query(ent["id"], hops=2) for ent in entities]
        documents = self.kg_store.documents_for_entities(entities, hops=2)
        return {
            "enabled": True,
            "entities": entities,
            "context": self.kg_store.context_for_entities(entities, hops=2),
            "neighbors": neighbors,
            "documents": documents,
        }

    def _augment_with_kg(
        self,
        candidates: List[Dict[str, Any]],
        kg_payload: Dict[str, Any],
        max_extra: int = 2,
    ) -> List[Dict[str, Any]]:
        """图谱增强召回：把命中实体关联到的文档片段补进候选列表，并标注为图谱补全。"""
        docs = kg_payload.get("documents") or []
        if self.kg_store is None or not docs:
            return candidates

        kg_names = [d.get("name", "") for d in docs if d.get("name")]
        existing_keys = {c["key"] for c in candidates}
        added: List[Dict[str, Any]] = []

        for doc in self.all_chunks:
            file_name = str(doc.metadata.get("file_name", ""))
            if not any(name and (name in file_name or file_name in name) for name in kg_names):
                continue
            key = self._doc_key(doc)
            if key in existing_keys:
                continue
            existing_keys.add(key)
            meta = doc.metadata or {}
            added.append(
                {
                    "key": key,
                    "doc": doc,
                    "source_path": meta.get("source_path", ""),
                    "file_name": meta.get("file_name", ""),
                    "file_type": meta.get("file_type", ""),
                    "chunk_id": meta.get("chunk_id", key),
                    "metadata": meta,
                    "bm25_score": 0.0,
                    "vector_score": 0.0,
                    "bm25_norm": 0.0,
                    "vector_norm": 0.0,
                    "rerank_score": None,
                    "rerank_norm": 0.0,
                    "final_score": 0.15,
                    "kg_expanded": True,
                }
            )
            if len(added) >= max_extra:
                break

        return candidates + added

    def vector_count(self) -> Optional[int]:
        """
        返回向量库当前文档数，方便测试是否入库成功。
        """
        try:
            collection = getattr(self.vectorstore, "_collection", None)
            if collection is not None and hasattr(collection, "count"):
                return int(collection.count())
        except Exception:
            pass
        return None

    def bm25_count(self) -> int:
        """
        BM25 侧的 chunk 数。
        """
        return len(self.all_chunks)

    # =========================
    # 文档入库
    # =========================
    def _prepare_chunks(self, p: Path, text: str, file_type: str) -> List[Document]:
        """
        把文本切成 chunks，并补充 chunk 级 metadata。
        关键修复：把文件名和文件类型放进 page_content，让 BM25 更容易命中标题/文件名相关查询。
        """
        base_doc = Document(
            page_content=f"文件名：{p.name}\n文件类型：{file_type}\n\n{text}",
            metadata={
                "source_path": str(p),
                "file_name": p.name,
                "file_type": file_type,
            },
        )

        chunks = self.splitter.split_documents([base_doc])

        source_uid = uuid.uuid4().hex[:8]
        for i, chunk in enumerate(chunks):
            chunk.metadata = chunk.metadata or {}
            chunk.metadata["chunk_index"] = i
            chunk.metadata["chunk_id"] = f"{p.stem}_{source_uid}_{i}"
            chunk.metadata["chunk_len"] = len(chunk.page_content)

        return chunks

    def ingest_file(self, file_path: str | Path) -> Dict[str, Any]:
        """
        把单个文件解析后入库。
        """
        p = Path(file_path)
        extracted = extract_text_from_file(p)

        if not extracted.get("ok") or not extracted.get("text"):
            return {
                "ok": False,
                "file_path": str(p),
                "file_type": extracted.get("file_type", "unknown"),
                "chunks": 0,
                "warning": extracted.get("warning", "no text"),
            }

        text = extracted["text"]
        file_type = extracted.get("file_type", "unknown")

        chunks = self._prepare_chunks(p, text, file_type)

        self.vectorstore.add_documents(chunks)
        self._persist_vectorstore()

        self._append_chunk_cache(chunks)

        self.all_chunks.extend(chunks)
        self._rebuild_bm25()

        return {
            "ok": True,
            "file_path": str(p),
            "file_type": file_type,
            "chunks": len(chunks),
            "warning": extracted.get("warning", ""),
        }

    def ingest_files(self, file_paths: List[str | Path]) -> Dict[str, Any]:
        """
        批量入库。
        """
        results = []
        total_chunks = 0
        total_ok = 0

        for fp in file_paths:
            r = self.ingest_file(fp)
            results.append(r)
            if r.get("ok"):
                total_ok += 1
                total_chunks += int(r.get("chunks", 0))

        self._persist_vectorstore()

        return {
            "ok": True,
            "files_total": len(file_paths),
            "files_ok": total_ok,
            "chunks_total": total_chunks,
            "vector_count": self.vector_count(),
            "bm25_count": self.bm25_count(),
            "results": results,
        }

    # =========================
    # 问答
    # =========================
    def answer(self, query: str, top_k: Optional[int] = None) -> Dict[str, Any]:
        """
        RAG 问答：
        1) 混合检索
        2) 拼接上下文
        3) LLM 生成
        """
        query = str(query or "").strip()
        if not query:
            return {
                "query": "",
                "answer_mode": "hybrid_bm25_vector_rerank",
                "answer": "问题为空，无法回答。",
                "retrieved": [],
                "context": "",
                "model_used": self.llm_model if self.llm_ready else "offline-extractive",
                "warning": "empty_query",
                "kg": {"enabled": self.kg_store is not None, "entities": [], "context": "", "neighbors": []},
                "vector_count": self.vector_count(),
                "bm25_count": self.bm25_count(),
            }

        k = int(top_k or self.top_k or 5)
        k = max(1, k)

        kg_payload = self._kg_payload(query)
        candidates = self._hybrid_retrieve(query, k)
        candidates = self._augment_with_kg(candidates, kg_payload)

        retrieved = []
        docs_for_context = []

        for item in candidates:
            doc = item["doc"]
            docs_for_context.append(doc)

            retrieved.append(
                {
                    "source_path": doc.metadata.get("source_path", ""),
                    "file_name": doc.metadata.get("file_name", ""),
                    "file_type": doc.metadata.get("file_type", ""),
                    "chunk_id": doc.metadata.get("chunk_id", ""),
                    "text_preview": truncate_text(doc.page_content, 1200),
                    "bm25_score": float(item.get("bm25_score", 0.0)),
                    "vector_score": float(item.get("vector_score", 0.0)),
                    "rerank_score": item.get("rerank_score", None),
                    "bm25_norm": float(item.get("bm25_norm", 0.0)),
                    "vector_norm": float(item.get("vector_norm", 0.0)),
                    "rerank_norm": float(item.get("rerank_norm", 0.0)),
                    "final_score": float(item.get("final_score", 0.0)),
                    "kg_expanded": bool(item.get("kg_expanded", False)),
                    "metadata": doc.metadata,
                }
            )

        if not docs_for_context:
            return {
                "query": query,
                "answer_mode": "hybrid_bm25_vector_rerank",
                "answer": "未检索到相关文档片段，暂时无法基于知识库回答。",
                "retrieved": [],
                "context": "",
                "model_used": self.llm_model if self.llm_ready else "offline-extractive",
                "warning": "no_retrieved_docs",
                "kg": self._kg_payload(query),
                "vector_count": self.vector_count(),
                "bm25_count": self.bm25_count(),
            }

        context_text = self._format_docs(docs_for_context)

        if kg_payload.get("context"):
            context_text = context_text + "\n\n知识图谱关联信息：\n" + kg_payload["context"]

        model_used = self.llm_model if self.llm_ready else "offline-extractive"
        answer_text = ""
        warning = ""
        answer_mode = "hybrid_bm25_vector_rerank"

        if self.llm_ready and self.llm is not None:
            rag_chain = (
                {
                    "context": RunnableLambda(lambda _: context_text),
                    "input": RunnablePassthrough(),
                }
                | self.prompt
                | self.llm
                | StrOutputParser()
            )
            try:
                answer_text = rag_chain.invoke(query)
                answer_mode = "llm_generated"
            except Exception as e:
                answer_text = self._extractive_answer(query, docs_for_context)
                answer_mode = "offline_extractive"
                warning = f"LLM 调用失败，已回退抽取式回答：{type(e).__name__}: {e}"
        else:
            answer_text = self._extractive_answer(query, docs_for_context)
            answer_mode = "offline_extractive"
            warning = self.llm_init_error

        return {
            "query": query,
            "answer_mode": answer_mode,
            "answer": answer_text,
            "retrieved": retrieved,
            "context": "\n\n".join(
                [f"[{x['file_name']}] {x['text_preview']}" for x in retrieved]
            ),
            "model_used": model_used,
            "warning": warning,
            "kg": kg_payload,
            "vector_count": self.vector_count(),
            "bm25_count": self.bm25_count(),
        }

    def health(self) -> Dict[str, Any]:
        sample_tokens = self.bm25_tokens[0][:20] if self.bm25_tokens else []
        cache_lines = 0
        try:
            if self.chunk_cache_path.exists():
                with open(self.chunk_cache_path, "r", encoding="utf-8") as f:
                    for _ in f:
                        cache_lines += 1
        except Exception:
            cache_lines = -1

        return {
            "ok": True,
            "persist_dir": self.persist_dir,
            "collection_name": self.collection_name,
            "top_k": self.top_k,
            "embedding": "local_hash_embeddings",
            "vector_count": self.vector_count(),
            "bm25_count": self.bm25_count(),
            "bm25_enabled": self.bm25 is not None,
            "bm25_sample_tokens": sample_tokens,
            "chunks_cache_exists": self.chunk_cache_path.exists(),
            "chunks_cache_lines": cache_lines,
            "reranker_enabled": self.reranker is not None,
            "reranker_model": self.reranker_model_name,
            "reranker_error": self.reranker_init_error,
            "llm_model": self.llm_model,
            "llm_ready": self.llm_ready,
            "llm_error": self.llm_init_error,
            "kg_enabled": self.kg_store is not None,
            "kg_stats": self.kg_store.stats() if self.kg_store is not None else None,
            "kg_error": self.kg_error,
            "answer_mode": "hybrid_bm25_vector_rerank",
        }
