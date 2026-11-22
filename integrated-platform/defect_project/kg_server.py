#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
kg_server.py — 视觉缺陷系统知识图谱模块（图数据库后端）

- 图数据库: KùzuDB（嵌入式 Cypher 图数据库, pip install kuzu）
- 存储位置: E:\\defect_project\\kg_data（用户要求全部数据存 E 盘）
- 若 kuzu 不可用，自动降级为 JSON 图后端（E:\\defect_project\\kg_data\\kg_graph.json）

节点: Run(运行批次) / Image(图片) / Roi(检测区域) / DefectType(缺陷类型) / Fact(事实知识)
关系: HAS_IMAGE(Run->Image) / DETECTED_IN(Image->Roi) / OF_TYPE(Image->DefectType) /
      ANOMALY_IN(Run->Roi) / ABOUT_RUN(Fact->Run)
"""
import json
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# =========================
# 配置
# =========================
KG_DIR = Path(os.getenv("KG_DATA_DIR", r"E:\defect_project\kg_data"))
KG_DIR.mkdir(parents=True, exist_ok=True)
KUZU_DB_PATH = KG_DIR / "kuzu_db"
JSON_GRAPH_PATH = KG_DIR / "kg_graph.json"

ROI_CN_MAP = {
    "LT_EAR": "左上耳",
    "RT_EAR": "右上耳",
    "LB_EAR": "左下耳",
    "RB_EAR": "右下耳",
}

try:
    import kuzu  # type: ignore
    HAS_KUZU = True
except Exception:
    HAS_KUZU = False


# =========================================================
# KuzuDB 后端
# =========================================================
class KuzuBackend:
    def __init__(self) -> None:
        self.db = kuzu.Database(str(KUZU_DB_PATH))
        self.conn = kuzu.Connection(self.db)
        self._ensure_schema()

    def _table_exists(self, name: str) -> bool:
        res = self.conn.execute("CALL show_tables() RETURN *;")
        rows = []
        while res.has_next():
            rows.append(res.get_next())
        # 列结构: [id, name, type, database name, comment]，表名在第 2 列
        return any(str(r[1]) == name for r in rows)

    def _ensure_schema(self) -> None:
        stmts = [
            "CREATE NODE TABLE IF NOT EXISTS Run (id STRING, created_at STRING, total INT64, "
            "ok_count INT64, ng_count INT64, fail_count INT64, ng_rate DOUBLE, input_path STRING, PRIMARY KEY (id))",
            "CREATE NODE TABLE IF NOT EXISTS Image (id STRING, name STRING, run_id STRING, "
            "result STRING, confidence DOUBLE, PRIMARY KEY (id))",
            "CREATE NODE TABLE IF NOT EXISTS Roi (name STRING, cn_name STRING, PRIMARY KEY (name))",
            "CREATE NODE TABLE IF NOT EXISTS DefectType (name STRING, PRIMARY KEY (name))",
            "CREATE NODE TABLE IF NOT EXISTS Fact (id STRING, content STRING, category STRING, "
            "created_at STRING, PRIMARY KEY (id))",
            "CREATE REL TABLE IF NOT EXISTS HAS_IMAGE (FROM Run TO Image)",
            "CREATE REL TABLE IF NOT EXISTS DETECTED_IN (FROM Image TO Roi, ng BOOL)",
            "CREATE REL TABLE IF NOT EXISTS OF_TYPE (FROM Image TO DefectType)",
            "CREATE REL TABLE IF NOT EXISTS ANOMALY_IN (FROM Run TO Roi, ng_rate DOUBLE)",
            "CREATE REL TABLE IF NOT EXISTS ABOUT_RUN (FROM Fact TO Run)",
        ]
        for stmt in stmts:
            try:
                self.conn.execute(stmt)
            except Exception:
                # 老版本 kuzu 不支持 IF NOT EXISTS 时退化为查表后创建
                pass
        if not self._table_exists("Run"):
            raise RuntimeError("kuzu 建表失败")

    def _run_cypher(self, query: str, params: Optional[dict] = None) -> List[Dict[str, Any]]:
        res = self.conn.execute(query, parameters=params or {})
        rows: List[Dict[str, Any]] = []
        col_names = res.get_column_names()
        while res.has_next():
            vals = res.get_next()
            row = {}
            for i, name in enumerate(col_names):
                v = vals[i]
                if hasattr(v, "to_dict"):
                    try:
                        v = v.to_dict()
                    except Exception:
                        v = str(v)
                row[name] = v
            rows.append(row)
        return rows

    def _load_run_data(self, run_dir: Path) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """优先读 agent/agent_result.json（含逐图与 ROI 明细），否则读 current.json。"""
        agent_result_path = run_dir / "agent" / "agent_result.json"
        if agent_result_path.exists():
            with open(agent_result_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data.get("results", []) or [], data.get("summary", {}) or {}

        current_path = run_dir / "current.json"
        if current_path.exists():
            with open(current_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data.get("results", []) or [], data.get("summary", {}) or {}

        return [], {}

    def _extract_defect(self, r: Dict[str, Any]) -> List[str]:
        """从单图结果中提取缺陷类型（top1_class 非 OK 即缺陷，status 字段不可靠）。"""
        defects: List[str] = []
        for roi in (r.get("roi_results", []) or []):
            cls = str(roi.get("top1_class", roi.get("class", "")) or "").strip()
            if cls and cls.upper() != "OK":
                defects.append(cls)
        return defects

    # ---------- 数据写入 ----------
    def ingest_run(self, run_id: str, run_dir: Path) -> Dict[str, Any]:
        results, summary_data = self._load_run_data(run_dir)
        if not results:
            return {"ok": False, "error": f"找不到逐图结果（agent/agent_result.json 或 current.json）: {run_dir}"}

        total = len(results)
        ok_count = sum(1 for r in results if str(r.get("final_result", "")).upper() == "OK")
        ng_count = sum(1 for r in results if str(r.get("final_result", "")).upper() == "NG")
        # 若 summary 已给出统计，以 summary 为准
        if summary_data.get("total"):
            total = int(summary_data["total"])
        ok_count = int(summary_data.get("ok_count", ok_count) or ok_count)
        ng_count = int(summary_data.get("ng_count", ng_count) or ng_count)
        fail_count = max(total - ok_count - ng_count, 0)
        ng_rate = round(ng_count / max(total, 1), 4)

        # 幂等：先删旧数据（注意 DETACH DELETE 不会删除邻居节点，Image 需单独清理）
        self.conn.execute("MATCH (i:Image {run_id: $id}) DETACH DELETE i", parameters={"id": run_id})
        self.conn.execute("MATCH (r:Run {id: $id}) DETACH DELETE r", parameters={"id": run_id})

        current_path = run_dir / "current.json"
        current = {}
        if current_path.exists():
            with open(current_path, "r", encoding="utf-8") as f:
                current = json.load(f)

        self.conn.execute(
            "CREATE (r:Run {id: $id, created_at: $created_at, total: $total, ok_count: $ok_count, "
            "ng_count: $ng_count, fail_count: $fail_count, ng_rate: $ng_rate, input_path: $input_path})",
            parameters={
                "id": run_id,
                "created_at": str(current.get("created_at", "") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
                "total": total,
                "ok_count": ok_count,
                "ng_count": ng_count,
                "fail_count": fail_count,
                "ng_rate": ng_rate,
                "input_path": str(current.get("input_path", "")),
            },
        )

        roi_ng: Dict[str, int] = {}
        defect_counts: Dict[str, int] = {}
        for r in results:
            img_raw = str(r.get("image_path", r.get("image", r.get("filename", "unknown"))))
            img_name = Path(img_raw).name
            img_id = f"{run_id}/{img_name}"
            final_result = str(r.get("final_result", "UNKNOWN")).upper()
            conf = float(r.get("final_confidence", r.get("avg_confidence", r.get("confidence", 0))) or 0)
            self.conn.execute(
                "CREATE (i:Image {id: $id, name: $name, run_id: $run_id, result: $result, confidence: $conf})",
                parameters={"id": img_id, "name": img_name, "run_id": run_id, "result": final_result, "conf": conf},
            )
            self.conn.execute(
                "MATCH (r:Run {id: $rid}), (i:Image {id: $iid}) CREATE (r)-[:HAS_IMAGE]->(i)",
                parameters={"rid": run_id, "iid": img_id},
            )

            for roi in (r.get("roi_results", []) or []):
                roi_name = str(roi.get("roi_name", roi.get("roi", "")))
                if not roi_name:
                    continue
                roi_cls = str(roi.get("top1_class", roi.get("class", "")) or "").strip()
                is_ng = bool(roi_cls) and roi_cls.upper() != "OK"
                if is_ng:
                    roi_ng[roi_name] = roi_ng.get(roi_name, 0) + 1
                self.conn.execute(
                    "MERGE (ro:Roi {name: $name, cn_name: $cn})",
                    parameters={"name": roi_name, "cn": ROI_CN_MAP.get(roi_name, roi_name)},
                )
                self.conn.execute(
                    "MATCH (i:Image {id: $iid}), (ro:Roi {name: $rname}) "
                    "CREATE (i)-[:DETECTED_IN {ng: $ng}]->(ro)",
                    parameters={"iid": img_id, "rname": roi_name, "ng": is_ng},
                )

            img_defects = self._extract_defect(r)
            for dtype in set(img_defects):
                defect_counts[dtype] = defect_counts.get(dtype, 0) + 1
                self.conn.execute(
                    "MERGE (d:DefectType {name: $name})", parameters={"name": dtype}
                )
                self.conn.execute(
                    "MATCH (i:Image {id: $iid}), (d:DefectType {name: $dname}) CREATE (i)-[:OF_TYPE]->(d)",
                    parameters={"iid": img_id, "dname": dtype},
                )

        for roi_name, ng_n in roi_ng.items():
            self.conn.execute(
                "MERGE (ro:Roi {name: $name, cn_name: $cn})",
                parameters={"name": roi_name, "cn": ROI_CN_MAP.get(roi_name, roi_name)},
            )
            self.conn.execute(
                "MATCH (r:Run {id: $rid}), (ro:Roi {name: $rname}) "
                "CREATE (r)-[:ANOMALY_IN {ng_rate: $ng_rate}]->(ro)",
                parameters={"rid": run_id, "rname": roi_name, "ng_rate": round(ng_n / max(total, 1), 4)},
            )

        return {"ok": True, "run_id": run_id, "total": total, "ok": ok_count, "ng": ng_count,
                "rois": roi_ng, "defects": defect_counts}

    def add_fact(self, content: str, category: str, run_id: str = "") -> Dict[str, Any]:
        fact_id = f"fact_{uuid.uuid4().hex[:10]}"
        self.conn.execute(
            "CREATE (f:Fact {id: $id, content: $content, category: $category, created_at: $created_at})",
            parameters={"id": fact_id, "content": content, "category": category,
                        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")},
        )
        if run_id:
            self.conn.execute(
                "MATCH (f:Fact {id: $fid}), (r:Run {id: $rid}) CREATE (f)-[:ABOUT_RUN]->(r)",
                parameters={"fid": fact_id, "rid": run_id},
            )
        return {"ok": True, "fact_id": fact_id}

    # ---------- 查询 ----------
    def stats(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"backend": "kuzu", "db_path": str(KUZU_DB_PATH)}
        for table in ("Run", "Image", "Roi", "DefectType", "Fact"):
            try:
                rows = self._run_cypher(f"MATCH (n:{table}) RETURN count(n) AS c;")
                out[table.lower()] = rows[0]["c"] if rows else 0
            except Exception:
                out[table.lower()] = 0
        return out

    def graph_export(self, limit: int = 300) -> Dict[str, Any]:
        nodes: List[Dict[str, Any]] = []
        edges: List[Dict[str, Any]] = []

        def add_node(nid: str, label: str, props: Dict[str, Any]) -> None:
            if len(nodes) < limit:
                nodes.append({"id": nid, "label": label, "props": props})

        def add_edge(src: str, dst: str, rel: str, props: Optional[Dict[str, Any]] = None) -> None:
            if len(edges) < limit * 2:
                edges.append({"source": src, "target": dst, "label": rel, "props": props or {}})

        for r in self._run_cypher("MATCH (r:Run) RETURN r ORDER BY r.created_at DESC LIMIT 20;"):
            n = r["r"]
            add_node(n["id"], "Run", {"run_id": n["id"], "ng_rate": n.get("ng_rate"),
                                      "total": n.get("total"), "created_at": n.get("created_at")})
            for e in self._run_cypher(
                "MATCH (r:Run {id: $id})-[:HAS_IMAGE]->(i:Image) RETURN i LIMIT 30;",
                {"id": n["id"]},
            ):
                img = e["i"]
                add_node(img["id"], "Image", {"name": img["name"], "result": img["result"]})
                add_edge(n["id"], img["id"], "HAS_IMAGE")
            for e in self._run_cypher(
                "MATCH (r:Run {id: $id})-[a:ANOMALY_IN]->(ro:Roi) RETURN ro, a;",
                {"id": n["id"]},
            ):
                roi = e["ro"]
                add_node(roi["name"], "Roi", {"name": roi["name"], "cn_name": roi.get("cn_name")})
                add_edge(n["id"], roi["name"], "ANOMALY_IN", {"ng_rate": e["a"].get("ng_rate")})

        for r in self._run_cypher("MATCH (d:DefectType) RETURN d LIMIT 20;"):
            add_node(r["d"]["name"], "DefectType", {"name": r["d"]["name"]})
        for r in self._run_cypher("MATCH (f:Fact) RETURN f LIMIT 30;"):
            add_node(r["f"]["id"], "Fact", {"content": r["f"]["content"], "category": r["f"]["category"]})
        for r in self._run_cypher("MATCH (i:Image)-[t:OF_TYPE]->(d:DefectType) RETURN i.id AS iid, d.name AS dname LIMIT 100;"):
            add_edge(r["iid"], r["dname"], "OF_TYPE")

        return {"ok": True, "nodes": nodes, "edges": edges}

    def query(self, question: str, top_n: int = 20) -> Dict[str, Any]:
        q = question.lower()
        records: List[Dict[str, Any]] = []
        answer_parts: List[str] = []

        m = re.search(r"(\d{4}[_-]\d{2}[_-]\d{2}[_-]\d{2}[_-]\d{2}[_-]\d{2})", question)
        run_id = m.group(1).replace("-", "_") if m else None

        if not run_id:
            rows = self._run_cypher("MATCH (r:Run) RETURN r ORDER BY r.created_at DESC LIMIT 1;")
            if rows:
                run_id = rows[0]["r"]["id"]

        if run_id:
            rows = self._run_cypher("MATCH (r:Run {id: $id}) RETURN r;", {"id": run_id})
            if rows:
                r = rows[0]["r"]
                answer_parts.append(
                    f"运行批次 {r['id']}：总数 {r.get('total')}，OK {r.get('ok_count')}，"
                    f"NG {r.get('ng_count')}，NG率 {round(float(r.get('ng_rate') or 0) * 100, 2)}%"
                )
                records.append({"type": "run", **{k: v for k, v in r.items()}})

        if any(kw in q for kw in ("roi", "ear", "耳", "区域", "位置")):
            rows = self._run_cypher(
                "MATCH (r:Run)-[a:ANOMALY_IN]->(ro:Roi) "
                f"WHERE r.id = $id RETURN ro.name AS roi, ro.cn_name AS cn, a.ng_rate AS ng_rate "
                f"ORDER BY a.ng_rate DESC LIMIT {top_n};",
                {"id": run_id or ""},
            )
            if rows:
                answer_parts.append("ROI 异常分布（按 NG 率降序）：" +
                                    "；".join(f"{x['cn'] or x['roi']}({x['roi']}) {round(float(x['ng_rate']) * 100, 2)}%" for x in rows))
                records.append({"type": "roi_stats", "items": rows})

        if any(kw in q for kw in ("缺陷", "类型", "crack", "裂纹", "defect")):
            rows = self._run_cypher(
                "MATCH (i:Image)-[:OF_TYPE]->(d:DefectType) WHERE i.run_id = $id "
                "RETURN d.name AS defect, count(i) AS cnt ORDER BY cnt DESC LIMIT 10;",
                {"id": run_id or ""},
            )
            if rows:
                answer_parts.append("缺陷类型分布：" + "；".join(f"{x['defect']} x{x['cnt']}" for x in rows))
                records.append({"type": "defect_stats", "items": rows})

        # Fact 知识检索（按包含关键词匹配）
        kws = [w for w in re.split(r"[\s，。？！,?.!]+", question) if len(w) >= 2][:6]
        facts = []
        for kw in kws:
            rows = self._run_cypher(
                "MATCH (f:Fact) WHERE toLower(f.content) CONTAINS $kw RETURN f LIMIT 10;",
                {"kw": kw.lower()},
            )
            facts.extend(rows)
            if len(facts) >= top_n:
                break
        if facts:
            seen = set()
            for row in facts:
                fid = row["f"]["id"]
                if fid in seen:
                    continue
                seen.add(fid)
                records.append({"type": "fact", **row["f"]})
            answer_parts.append(f"匹配到 {len(seen)} 条相关事实知识。")

        graph = self._neighborhood(run_id, top_n)
        return {
            "ok": True,
            "backend": "kuzu",
            "run_id": run_id,
            "answer_text": "\n".join(answer_parts) or "知识图谱中暂无与该问题直接匹配的内容。",
            "records": records,
            "graph": graph,
        }

    def _neighborhood(self, run_id: Optional[str], top_n: int) -> Dict[str, Any]:
        nodes: List[Dict[str, Any]] = []
        edges: List[Dict[str, Any]] = []
        if not run_id:
            return {"nodes": nodes, "edges": edges}
        try:
            rows = self._run_cypher(
                "MATCH (r:Run {id: $id})-[:HAS_IMAGE]->(i:Image) RETURN i LIMIT $n;",
                {"id": run_id, "n": top_n},
            )
            for row in rows:
                img = row["i"]
                nodes.append({"id": img["id"], "label": "Image",
                              "props": {"name": img["name"], "result": img["result"]}})
                edges.append({"source": run_id, "target": img["id"], "label": "HAS_IMAGE"})
            rows = self._run_cypher(
                "MATCH (r:Run {id: $id})-[a:ANOMALY_IN]->(ro:Roi) RETURN ro, a;", {"id": run_id}
            )
            for row in rows:
                nodes.append({"id": row["ro"]["name"], "label": "Roi",
                              "props": {"name": row["ro"]["name"]}})
                edges.append({"source": run_id, "target": row["ro"]["name"], "label": "ANOMALY_IN"})
            nodes.append({"id": run_id, "label": "Run", "props": {"run_id": run_id}})
        except Exception:
            pass
        return {"nodes": nodes, "edges": edges}


# =========================================================
# JSON 降级后端
# =========================================================
class JsonBackend:
    """kuzu 不可用时的纯 JSON 图存储（结构兼容同一 API）。"""

    def __init__(self) -> None:
        if JSON_GRAPH_PATH.exists():
            with open(JSON_GRAPH_PATH, "r", encoding="utf-8") as f:
                self.data = json.load(f)
        else:
            self.data = {"nodes": {}, "edges": []}
        self._save()

    def _save(self) -> None:
        with open(JSON_GRAPH_PATH, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False)

    def _add_node(self, nid: str, label: str, props: Dict[str, Any]) -> None:
        if nid not in self.data["nodes"]:
            self.data["nodes"][nid] = {"label": label, "props": props}
        else:
            self.data["nodes"][nid]["props"].update(props)

    def _add_edge(self, src: str, dst: str, rel: str, props: Optional[Dict[str, Any]] = None) -> None:
        edge = {"source": src, "target": dst, "label": rel, "props": props or {}}
        if edge not in self.data["edges"]:
            self.data["edges"].append(edge)

    def _load_run_data(self, run_dir: Path) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        agent_result_path = run_dir / "agent" / "agent_result.json"
        if agent_result_path.exists():
            with open(agent_result_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data.get("results", []) or [], data.get("summary", {}) or {}
        current_path = run_dir / "current.json"
        if current_path.exists():
            with open(current_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data.get("results", []) or [], data.get("summary", {}) or {}
        return [], {}

    def _extract_defect(self, r: Dict[str, Any]) -> List[str]:
        defects: List[str] = []
        for roi in (r.get("roi_results", []) or []):
            status = str(roi.get("status", roi.get("result", ""))).upper()
            cls = str(roi.get("top1_class", roi.get("class", "")) or "").strip()
            if status == "NG" and cls and cls.upper() != "OK":
                defects.append(cls)
        return defects

    def ingest_run(self, run_id: str, run_dir: Path) -> Dict[str, Any]:
        results, summary_data = self._load_run_data(run_dir)
        if not results:
            return {"ok": False, "error": f"找不到逐图结果（agent/agent_result.json 或 current.json）: {run_dir}"}

        total = len(results)
        ok_count = sum(1 for r in results if str(r.get("final_result", "")).upper() == "OK")
        ng_count = sum(1 for r in results if str(r.get("final_result", "")).upper() == "NG")
        if summary_data.get("total"):
            total = int(summary_data["total"])
        ok_count = int(summary_data.get("ok_count", ok_count) or ok_count)
        ng_count = int(summary_data.get("ng_count", ng_count) or ng_count)

        current_path = run_dir / "current.json"
        current = {}
        if current_path.exists():
            with open(current_path, "r", encoding="utf-8") as f:
                current = json.load(f)

        # 清除旧的同 run 数据
        self.data["nodes"] = {k: v for k, v in self.data["nodes"].items()
                              if not (k.startswith(f"{run_id}/") or k == run_id)}
        self.data["edges"] = [e for e in self.data["edges"]
                              if e["source"] != run_id and not str(e["target"]).startswith(f"{run_id}/")]

        self._add_node(run_id, "Run", {
            "run_id": run_id,
            "created_at": str(current.get("created_at", "") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            "total": total, "ok_count": ok_count, "ng_count": ng_count,
            "ng_rate": round(ng_count / max(total, 1), 4),
        })

        roi_ng: Dict[str, int] = {}
        defect_counts: Dict[str, int] = {}
        for r in results:
            img_raw = str(r.get("image_path", r.get("image", r.get("filename", "unknown"))))
            img_name = Path(img_raw).name
            img_id = f"{run_id}/{img_name}"
            final_result = str(r.get("final_result", "UNKNOWN")).upper()
            conf = float(r.get("final_confidence", r.get("avg_confidence", r.get("confidence", 0))) or 0)
            self._add_node(img_id, "Image", {"name": img_name, "run_id": run_id,
                                             "result": final_result, "confidence": conf})
            self._add_edge(run_id, img_id, "HAS_IMAGE")

            for roi in (r.get("roi_results", []) or []):
                roi_name = str(roi.get("roi_name", roi.get("roi", "")))
                if not roi_name:
                    continue
                roi_cls = str(roi.get("top1_class", roi.get("class", "")) or "").strip()
                is_ng = bool(roi_cls) and roi_cls.upper() != "OK"
                self._add_node(roi_name, "Roi", {"name": roi_name,
                                                 "cn_name": ROI_CN_MAP.get(roi_name, roi_name)})
                self._add_edge(img_id, roi_name, "DETECTED_IN", {"ng": is_ng})
                if is_ng:
                    roi_ng[roi_name] = roi_ng.get(roi_name, 0) + 1

            for dtype in set(self._extract_defect(r)):
                defect_counts[dtype] = defect_counts.get(dtype, 0) + 1
                self._add_node(dtype, "DefectType", {"name": dtype})
                self._add_edge(img_id, dtype, "OF_TYPE")

        for roi_name, ng_n in roi_ng.items():
            self._add_node(roi_name, "Roi", {"name": roi_name,
                                             "cn_name": ROI_CN_MAP.get(roi_name, roi_name)})
            self._add_edge(run_id, roi_name, "ANOMALY_IN",
                           {"ng_rate": round(ng_n / max(total, 1), 4)})

        self._save()
        return {"ok": True, "run_id": run_id, "total": total, "ok": ok_count, "ng": ng_count,
                "rois": roi_ng, "defects": defect_counts}

    def add_fact(self, content: str, category: str, run_id: str = "") -> Dict[str, Any]:
        fact_id = f"fact_{uuid.uuid4().hex[:10]}"
        self._add_node(fact_id, "Fact", {"content": content, "category": category,
                                         "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
        if run_id:
            self._add_edge(fact_id, run_id, "ABOUT_RUN")
        self._save()
        return {"ok": True, "fact_id": fact_id}

    def stats(self) -> Dict[str, Any]:
        counts: Dict[str, int] = {}
        for v in self.data["nodes"].values():
            counts[v["label"]] = counts.get(v["label"], 0) + 1
        return {"backend": "json", "db_path": str(JSON_GRAPH_PATH),
                "run": counts.get("Run", 0), "image": counts.get("Image", 0),
                "roi": counts.get("Roi", 0), "defecttype": counts.get("DefectType", 0),
                "fact": counts.get("Fact", 0), "edge_count": len(self.data["edges"])}

    def graph_export(self, limit: int = 300) -> Dict[str, Any]:
        runs = sorted([n for n in self.data["nodes"].items() if n[1]["label"] == "Run"],
                      key=lambda kv: str(kv[1]["props"].get("created_at", "")), reverse=True)[:20]
        keep_run_ids = {k for k, _ in runs}
        nodes = [{"id": k, "label": v["label"], "props": v["props"]}
                 for k, v in self.data["nodes"].items()
                 if v["label"] in ("Roi", "DefectType", "Fact")
                 or (v["label"] == "Run" and k in keep_run_ids)
                 or (v["label"] == "Image" and v["props"].get("run_id") in keep_run_ids)]
        node_ids = {n["id"] for n in nodes}
        edges = [e for e in self.data["edges"] if e["source"] in node_ids and e["target"] in node_ids]
        return {"ok": True, "nodes": nodes[:limit], "edges": edges[: limit * 2]}

    def query(self, question: str, top_n: int = 20) -> Dict[str, Any]:
        q = question.lower()
        records: List[Dict[str, Any]] = []
        answer_parts: List[str] = []

        runs = sorted([n for n in self.data["nodes"].items() if n[1]["label"] == "Run"],
                      key=lambda kv: str(kv[1]["props"].get("created_at", "")), reverse=True)
        m = re.search(r"(\d{4}[_-]\d{2}[_-]\d{2}[_-]\d{2}[_-]\d{2}[_-]\d{2})", question)
        run_id = None
        if m:
            for rid, _ in runs:
                if rid == m.group(1).replace("-", "_"):
                    run_id = rid
        if not run_id and runs:
            run_id = runs[0][0]

        if run_id:
            props = self.data["nodes"][run_id]["props"]
            answer_parts.append(
                f"运行批次 {run_id}：总数 {props.get('total')}，OK {props.get('ok_count')}，"
                f"NG {props.get('ng_count')}，NG率 {round(float(props.get('ng_rate') or 0) * 100, 2)}%"
            )
            records.append({"type": "run", **props})

        anomalies = [(e["target"], e["props"]) for e in self.data["edges"]
                     if e["source"] == run_id and e["label"] == "ANOMALY_IN"]
        if anomalies and any(kw in q for kw in ("roi", "ear", "耳", "区域", "位置", "异常")):
            anomalies.sort(key=lambda x: -float(x[1].get("ng_rate", 0)))
            parts = [f"{self.data['nodes'][t]['props'].get('cn_name', t)}({t}) {round(float(p['ng_rate']) * 100, 2)}%"
                     for t, p in anomalies[:top_n]]
            answer_parts.append("ROI 异常分布（按 NG 率降序）：" + "；".join(parts))
            records.append({"type": "roi_stats", "items": parts})

        facts = [{"id": k, **v["props"]} for k, v in self.data["nodes"].items()
                 if v["label"] == "Fact"]
        kws = [w for w in re.split(r"[\s，。？！,?.!]+", question) if len(w) >= 2][:6]
        matched = [f for f in facts if any(kw.lower() in str(f.get("content", "")).lower() for kw in kws)]
        for f in matched[:top_n]:
            records.append({"type": "fact", **f})
        if matched:
            answer_parts.append(f"匹配到 {len(matched)} 条相关事实知识。")

        graph = {"nodes": [], "edges": []}
        if run_id:
            graph["nodes"].append({"id": run_id, "label": "Run", "props": self.data["nodes"][run_id]["props"]})
            for e in self.data["edges"]:
                if e["source"] == run_id and len(graph["nodes"]) < top_n + 6:
                    tgt = self.data["nodes"].get(e["target"])
                    if tgt:
                        graph["nodes"].append({"id": e["target"], "label": tgt["label"], "props": tgt["props"]})
                    graph["edges"].append(e)

        return {"ok": True, "backend": "json", "run_id": run_id,
                "answer_text": "\n".join(answer_parts) or "知识图谱中暂无与该问题直接匹配的内容。",
                "records": records, "graph": graph}


# =========================================================
# 单例 + 对外 API
# =========================================================
_backend = None

def get_backend():
    global _backend
    if _backend is None:
        if HAS_KUZU:
            try:
                _backend = KuzuBackend()
            except Exception as e:
                print(f"[kg] kuzu 初始化失败，降级 JSON 后端: {e}")
                _backend = JsonBackend()
        else:
            print("[kg] 未安装 kuzu，使用 JSON 图后端")
            _backend = JsonBackend()
    return _backend


def ingest_latest_run(base_dir: Path, max_runs: int = 5) -> Dict[str, Any]:
    """把最近 N 次视觉运行导入知识图谱。"""
    results = []
    run_dirs = sorted([p for p in base_dir.iterdir() if p.is_dir()], reverse=True)[:max_runs]
    for run_dir in run_dirs:
        b = get_backend()
        results.append(b.ingest_run(run_dir.name, run_dir))
    return {"ok": True, "ingested": results}


if __name__ == "__main__":
    import sys
    base = Path(os.getenv("VISION_BRIDGE_BASE_DIR", r"E:\defect_project\gui_runs"))
    print(json.dumps(ingest_latest_run(base), ensure_ascii=False, indent=2))
    print(json.dumps(get_backend().stats(), ensure_ascii=False, indent=2))
    if len(sys.argv) > 1:
        print(json.dumps(get_backend().query(sys.argv[1]), ensure_ascii=False, indent=2))
