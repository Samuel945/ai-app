# -*- coding: utf-8 -*-
"""
知枢 KnowHub 知识图谱存储（原型用 networkx 属性图实现）。

节点类型：Document / Section / Term / Department / Person / Version
关系类型：CONTAINS / DEFINES / REFERENCES / RESPONSIBLE_FOR /
          SUPERSEDES / RELATED_TO / MEMBER_OF

图谱以 triples.json 为落盘文件，支持：
- 实体名称 / 别名解析
- 文本中的实体识别（供检索时做邻居扩展）
- 多跳邻居遍历与关联文档回溯
- 图谱统计与导出
"""
from __future__ import annotations

import json
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import networkx as nx


class KGStore:
    def __init__(self, triples_path: str | Path):
        self.triples_path = Path(triples_path)
        self.graph = nx.MultiDiGraph()
        self._name_index: Dict[str, Dict[str, Any]] = {}
        self.load()

    # ------------------------------------------------------------------ 落盘

    def load(self) -> None:
        self.graph.clear()
        self._name_index.clear()
        if not self.triples_path.exists():
            return
        payload = json.loads(self.triples_path.read_text(encoding="utf-8"))
        for node in payload.get("nodes", []):
            nid = str(node["id"])
            props = dict(node.get("props", {}))
            self.graph.add_node(nid, type=node.get("type", "Unknown"), **props)
            aliases = list(props.get("aliases", []) or [])
            self._name_index[nid] = {
                "id": nid,
                "type": node.get("type", "Unknown"),
                "name": props.get("name", nid),
                "aliases": aliases,
            }
        for edge in payload.get("edges", []):
            self.graph.add_edge(
                str(edge["source"]),
                str(edge["target"]),
                relation=edge.get("relation", "RELATED_TO"),
                **dict(edge.get("props", {})),
            )

    def save(self) -> None:
        self.triples_path.parent.mkdir(parents=True, exist_ok=True)
        nodes: List[Dict[str, Any]] = []
        for nid, attr in self.graph.nodes(data=True):
            props = {k: v for k, v in attr.items() if k != "type"}
            nodes.append({"id": nid, "type": attr.get("type", "Unknown"), "props": props})
        edges: List[Dict[str, Any]] = []
        for u, v, attr in self.graph.edges(data=True):
            props = {k: val for k, val in attr.items() if k != "relation"}
            edges.append({"source": u, "relation": attr.get("relation", "RELATED_TO"), "target": v, "props": props})
        self.triples_path.write_text(
            json.dumps({"nodes": nodes, "edges": edges}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    # ------------------------------------------------------------------ 解析

    def resolve(self, name: str) -> Optional[str]:
        """按 id / 名称 / 别名解析实体，返回节点 id。"""
        if not name:
            return None
        raw = str(name).strip()
        if raw in self.graph.nodes:
            return raw
        key = raw.casefold()
        for nid, info in self._name_index.items():
            if info["name"].casefold() == key:
                return nid
            if any(alias.casefold() == key for alias in info["aliases"]):
                return nid
        return None

    def match_entities(self, text: str) -> List[Dict[str, Any]]:
        """识别文本中出现的实体（名称或别名子串命中，长词优先避免短别名抢占）。"""
        if not text:
            return []
        folded = str(text).casefold()
        scored: List[Tuple[int, Dict[str, Any]]] = []
        seen = set()
        for nid, info in self._name_index.items():
            candidates = [info["name"], *info["aliases"]]
            matched_len = 0
            for c in candidates:
                if c and c.casefold() in folded:
                    matched_len = max(matched_len, len(c))
            if matched_len > 0 and nid not in seen:
                seen.add(nid)
                scored.append(
                    (
                        matched_len,
                        {"id": nid, "type": info["type"], "name": info["name"]},
                    )
                )
        scored.sort(key=lambda x: x[0], reverse=True)
        return [item for _, item in scored]

    def related_documents(self, entity_id: str, hops: int = 2) -> List[Dict[str, Any]]:
        """沿图谱走到关联的 Document 节点（按节点 id 去重）。"""
        docs = self.related_docs(entity_id, hops=hops)
        seen = set()
        out: List[Dict[str, Any]] = []
        for d in docs:
            if d["id"] not in seen:
                seen.add(d["id"])
                out.append(d)
        return out

    def documents_for_entities(self, entities: List[Dict[str, Any]], hops: int = 2) -> List[Dict[str, Any]]:
        """聚合多个实体关联到的文档节点（实体本身为文档时一并纳入），按 id 去重保序。"""
        out: List[Dict[str, Any]] = []
        seen = set()
        for ent in entities:
            if ent.get("type") == "Document" and ent["id"] not in seen:
                seen.add(ent["id"])
                out.append({"id": ent["id"], "type": "Document", "name": ent["name"]})
            for doc in self.related_documents(ent["id"], hops=hops):
                if doc["id"] not in seen:
                    seen.add(doc["id"])
                    out.append(doc)
        return out

    # ------------------------------------------------------------------ 遍历

    def neighbors(self, entity_id: str, hops: int = 1) -> List[Dict[str, Any]]:
        if entity_id not in self.graph:
            return []
        hops = max(1, int(hops))
        visited = {entity_id}
        queue: deque[tuple[str, int]] = deque([(entity_id, 0)])
        result: List[Dict[str, Any]] = []
        while queue:
            current, depth = queue.popleft()
            if depth >= hops:
                continue
            for _, nbr, attr in self.graph.out_edges(current, data=True):
                if nbr == entity_id or nbr in visited:
                    continue
                visited.add(nbr)
                queue.append((nbr, depth + 1))
                result.append(self._neighbor_item(current, nbr, attr, "out"))
            for nbr, _, attr in self.graph.in_edges(current, data=True):
                if nbr == entity_id or nbr in visited:
                    continue
                visited.add(nbr)
                queue.append((nbr, depth + 1))
                result.append(self._neighbor_item(current, nbr, attr, "in"))
        return self._dedup_neighbors(result)

    def _neighbor_item(self, current: str, nbr: str, attr: Dict[str, Any], direction: str) -> Dict[str, Any]:
        nattr = self.graph.nodes[nbr]
        return {
            "id": nbr,
            "type": nattr.get("type", "Unknown"),
            "name": nattr.get("name", nbr),
            "relation": attr.get("relation", "RELATED_TO"),
            "direction": direction,
        }

    @staticmethod
    def _dedup_neighbors(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        seen = set()
        out: List[Dict[str, Any]] = []
        for item in items:
            key = (item["id"], item["relation"], item["direction"])
            if key not in seen:
                seen.add(key)
                out.append(item)
        return out

    def related_docs(self, entity_id: str, hops: int = 2) -> List[Dict[str, Any]]:
        """沿图谱走到关联的 Document 节点。"""
        docs: List[Dict[str, Any]] = []
        for item in self.neighbors(entity_id, hops=hops):
            if item["type"] == "Document":
                docs.append(item)
        return self._dedup_neighbors(docs)

    def query(self, name: str, hops: int = 1) -> Dict[str, Any]:
        nid = self.resolve(name)
        if nid is None:
            return {"found": False, "query": name, "neighbors": [], "docs": []}
        attr = self.graph.nodes[nid]
        neighbors = self.neighbors(nid, hops=hops)
        docs = self.related_docs(nid, hops=max(1, hops))
        return {
            "found": True,
            "entity": {
                "id": nid,
                "type": attr.get("type", "Unknown"),
                "name": attr.get("name", nid),
                "props": {k: v for k, v in attr.items() if k != "type"},
            },
            "neighbors": neighbors,
            "docs": docs,
        }

    def context_for_entities(self, entities: List[Dict[str, Any]], hops: int = 2) -> str:
        """把命中实体的多跳邻居与关联文档拼成检索上下文补充文本。"""
        lines: List[str] = []
        for ent in entities:
            nid = ent["id"]
            nbrs = self.neighbors(nid, hops=hops)
            docs = self.related_documents(nid, hops=hops)
            if not nbrs and not docs:
                continue
            desc = "；".join(
                f"{b['relation']} {b['name']}({b['type']})" for b in nbrs[:8]
            )
            doc_names = "、".join(d["name"] for d in docs[:5])
            suffix = f"；关联文档：{doc_names}" if doc_names else ""
            lines.append(f"[{ent['name']}] 图谱关联：{desc}{suffix}")
        return "\n".join(lines)

    # ------------------------------------------------------------------ 统计

    def stats(self) -> Dict[str, Any]:
        node_types: Dict[str, int] = {}
        rel_types: Dict[str, int] = {}
        for _, attr in self.graph.nodes(data=True):
            t = attr.get("type", "Unknown")
            node_types[t] = node_types.get(t, 0) + 1
        for _, _, attr in self.graph.edges(data=True):
            r = attr.get("relation", "RELATED_TO")
            rel_types[r] = rel_types.get(r, 0) + 1
        return {
            "node_count": self.graph.number_of_nodes(),
            "edge_count": self.graph.number_of_edges(),
            "node_types": node_types,
            "relation_types": rel_types,
        }

    def export(self) -> Dict[str, Any]:
        nodes = [
            {"id": nid, "type": attr.get("type", "Unknown"), "props": {k: v for k, v in attr.items() if k != "type"}}
            for nid, attr in self.graph.nodes(data=True)
        ]
        edges = [
            {"source": u, "relation": attr.get("relation", "RELATED_TO"), "target": v, "props": {k: val for k, val in attr.items() if k != "relation"}}
            for u, v, attr in self.graph.edges(data=True)
        ]
        return {"nodes": nodes, "edges": edges}
