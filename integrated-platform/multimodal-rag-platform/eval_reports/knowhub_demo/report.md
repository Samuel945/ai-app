# KnowHub 演示评测报告

## 总览
- total_samples: 12
- avg_latency_ms: 67693.55
- hit_at_1: 0.8333
- hit_at_3: 1.0
- hit_at_5: 1.0
- mrr_at_5: 0.9028
- avg_keyword_coverage: 0.9722
- llm_generated: 12
- offline_extractive: 0
- kg_entity_hits: 6

## 引擎状态
- LLM 就绪: True
- 重排序: True (E:\projects\multimodal-rag-platform\.kode\models\bge-reranker-base)
- 向量库: 7，BM25: 7
- 图谱: {'node_count': 22, 'edge_count': 24, 'node_types': {'Document': 7, 'Term': 9, 'Department': 3, 'Person': 3}, 'relation_types': {'CONTAINS': 1, 'DEFINES': 10, 'SUPERSEDES': 1, 'RELATED_TO': 5, 'RESPONSIBLE_FOR': 4, 'MEMBER_OF': 3}}

## 明细
| id | hit@5 | mrr@5 | kw_cov | mode | 命中实体 | 问题 |
|---|---:|---:|---:|---|---|---|
| q01 | 1 | 1.0 | 1.0 | llm_generated | 统一身份认证 | 统一身份认证是什么，在哪份制度里 |
| q02 | 1 | 1.0 | 1.0 | llm_generated |  | 账号权限申请的流程是什么 |
| q03 | 1 | 1.0 | 1.0 | llm_generated |  | 员工离职后权限如何处理 |
| q04 | 1 | 1.0 | 0.6667 | llm_generated | 文档版本 | 文档版本号是怎么管理的 |
| q05 | 1 | 1.0 | 1.0 | llm_generated |  | 忘记密码应该怎么办 |
| q06 | 1 | 1.0 | 1.0 | llm_generated |  | 哪个部门负责账号与权限制度 |
| q07 | 1 | 1.0 | 1.0 | llm_generated | 向量检索 | 向量检索是什么原理 |
| q08 | 1 | 1.0 | 1.0 | llm_generated | BM25 | BM25 是哪种检索方式 |
| q09 | 1 | 1.0 | 1.0 | llm_generated | 知识图谱、三元组 | 什么是知识图谱和三元组 |
| q10 | 1 | 0.5 | 1.0 | llm_generated | 混合检索 | 混合检索结合了哪些环节 |
| q11 | 1 | 1.0 | 1.0 | llm_generated |  | 新入职员工有哪些培训安排 |
| q12 | 1 | 0.3333 | 1.0 | llm_generated |  | 术语定义在哪里查 |