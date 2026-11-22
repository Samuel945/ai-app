# -*- coding: utf-8 -*-
"""临时诊断：只加载图谱，统计每条问题命中的实体。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.kg import KGStore

kg = KGStore(ROOT / "data" / "knowhub" / "kg" / "triples.json")

qa = [json.loads(l) for l in (ROOT / "data" / "knowhub" / "qa" / "seed_qa.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
for item in qa:
    hits = kg.match_entities(item["question"])
    names = [h["name"] for h in hits]
    docs = [d["name"] for d in kg.documents_for_entities(hits, hops=2)]
    q = kg.query(hits[0]["id"], hops=2) if hits else {"found": False, "neighbors": []}
    print(f"{item['id']} 命中={names} found={q['found']} 邻居={len(q['neighbors'])} 关联文档={sorted(set(docs))}  | {item['question']}")
