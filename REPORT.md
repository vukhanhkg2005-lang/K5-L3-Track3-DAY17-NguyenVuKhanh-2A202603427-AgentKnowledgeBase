# Báo cáo Lab Day 17 — Agent Knowledge Base

**Họ tên:** Nguyễn Vũ Khanh · **MSSV:** 2A202603427 · **Provider / model:** `LLM_PROVIDER=openai` (OpenRouter), `MODEL_STRONG=openai/gpt-4.1-mini`, `MODEL_FAST=google/gemini-2.5-flash-lite`

## 0. Đọc repo (mục 0.1)

1. Vì sao benchmark công bằng giữa các hệ thống? Token của các thread song song được cộng vào đâu?
   Mọi hệ thống đều gọi `llm.chat()` với cùng `MODEL_STRONG`, cùng `ANSWER_SYSTEM` và `max_tokens=500` trong [`kb/flat_rag.py`](kb/flat_rag.py), chỉ thay đổi `context`. Khi chạy song song (`imap()`/`pmap()` trong [`kb/llm.py`](kb/llm.py)), mỗi thread tích luỹ vào `threading.local()` (`_local.usage`) rồi cộng vào `parent` dưới `threading.Lock()` (`_merge`).

2. Metadata của một trang trong `data/raw/`; `prev/next`, `links`, `symbols` dùng ở phần nào?
   Front-matter gồm `url`, `title`, `section`, `prev`, `next`, `links`, `symbols`. `links`/`next` dùng trong `tool_follow_links` ([`kb/agentic_rag.py`](kb/agentic_rag.py)); toàn bộ `section`, `next`, `links`, `symbols` dùng để dựng lớp deterministic trong [`kb/graph_build.py`](kb/graph_build.py).

3. Các loại câu hỏi trong `questions.json`; loại nào bạn đoán flat RAG sẽ thua (ghi lại để đối chiếu ở mục 7)?
   [`data/questions.json`](data/questions.json) gồm 25 câu: `single_hop` (13), `multi_hop` (4), `cross_component` (3), `aggregation` (2), `unanswerable` (2), `conflict` (1). Dự đoán `flat` RAG dễ thua ở `multi_hop`, `cross_component` và `conflict`.

## 1. Khám phá corpus

| Section | Số trang |
|---|---:|
| `timeline-js` | 24 |
| `timeline-react` | 21 |
| `examples` | 13 |
| `features` | 12 |
| `installing` | 10 |
| `basics` | 8 |
| `best-practices` | 7 |
| `integrations` | 6 |
| `about` | 5 |
| `graph-nexus` | 3 |
| `site` | 1 |
| **Tổng** | **110** |

Trang dài nhất / ngắn nhất: `graph-nexus-timeline-js-api` (41.246 ký tự) / `examples-teammessages` (105 ký tự) · Số cặp gần trùng: 16 cặp (`timeline-react-*` ↔ `timeline-js-*`, Jaccard shingle 5 từ ≥ 0,5) · Top symbol: `Chart.load` (12), `Chart.layout` (10), `Chart.foreground` (8), `Chart.expand` / `Chart.options` / `Chart.merge` / `Chart.setProperties` / `Graph.neighbours` (6).

Nhận xét (2–4 câu): đặc điểm nào làm chunk-level retrieval khó?
Trùng lặp lớn giữa `timeline-js` và `timeline-react` dễ làm loãng top-k của BM25; nhiều trang API dài 14K–41K ký tự dễ mất ngữ cảnh nếu cắt cố định; kiến thức ràng buộc nằm rải nhiều trang (`3d-view` + `map-mode`) và có mâu thuẫn giữa `pdf-export` với `security`/`third-party-libraries`.

## 2. Chunking, BM25, flat RAG

`fixed_chunks`: 499 chunks (max 1.200) · `heading_chunks`: 812 chunks (trung vị 389, max 2.581 do giữ nguyên 1 code fence JS ở `plain-javascript#5` để không cắt giữa ```` ``` ````, các bảng/đoạn khác `<= 2.000`). Recall top-6 trên 23 câu trả lời được: `fixed` = **0,920** (19/23), `heading` = **0,935** (20/23).

| Câu hỏi | Gold page | `fixed` top-6 có gold? | `heading` top-6 có gold? |
|---|---|---|---|
| `q01` | `graph-nexus-integrations-webgl` | Có (1,00) | Có (1,00) |
| `q04` | `combos`, `layout-basics` | Có (1,00) | Có (1,00) |
| `q06` | `self-links`, `graph-centrality` | Có (1,00) | Có (1,00) |
| `q09` | `map-mode`, `combos` | Thiếu `combos` (0,50) | Thiếu `combos` (0,50) |
| `q10` | `3d-view`, `map-mode` | Thiếu `map-mode` (0,50) | Thiếu `map-mode` (0,50) |
| `q11` | `pdf-export`, `security`, `third-party-libraries` | Thiếu `pdf-export` (0,67) | **Có đủ 3/3 (1,00)** |
| `q14` | `timeline-react-migration`, `timeline-js-migration` | Có (1,00) | Có (1,00) |
| `q18` | `deprecation-process`, `upgrading` | Thiếu `upgrading` (0,50) | Thiếu `upgrading` (0,50) |

Vì sao breadcrumb và tokenizer tách `camelCase` giúp BM25?
Breadcrumb (`Title > H2 > H3`) giữ chủ ngữ cho các mục ngắn như `PDF Export > Dependencies` (giúp `heading` kéo đúng `pdf-export` ở `q11`), còn tokenizer tách `camelCase`/`dotted.names` giúp khớp cả tên hàm chính xác (`GraphNexus.webGLSupport`) lẫn từ khoá tự nhiên.

## 3. Agentic loop

| Câu | Số bước | Chuỗi hành động | Dừng vì |
|---|---:|---|---|
| `q01` (dừng ngay bước 1) | 1 | `answer()` | `sufficient=True` ngay sau `tool_search` đầu |
| (phải `follow_links`) | – | *(Không có câu nào chọn `follow_links` với `MODEL_FAST`; `q07` chọn `search` 3 bước)* | 22/25 câu dừng bước 1; `q07` chạy `search("centrality measures")` → `search("Degree centrality link direction")` → lặp lại và dừng do kẹt (`added=0`) |
| `q24` | 3 | `search("Nexus commercial license cost")` → `search("... per developer seat")` → lặp lại | Kẹt (`added=0`), `sufficient=False` |

Agentic tốn thêm bao nhiêu lời gọi LLM / token so với flat?
Trên 25 câu, `agentic` tốn **55** lời gọi LLM (46.902 token vào / 3.050 ra, \$0,0006/câu) so với `flat` tốn **25** lời gọi (24.989 vào / 2.071 ra, \$0,0005/câu), tức tốn thêm **30** lời gọi `fast` (+1,2 gọi/câu).

## 4. Compiled wiki

- Dòng `CONFLICT:` tìm được (trích nguyên văn) và kết quả kiểm tra trên trang gốc:
  `data/wiki/_lint.md` có **21 dòng** bắt đầu bằng `CONFLICT:` (gồm 1 dòng cắt dở ở `frameworks` và ~10 dòng chỉ là khác biệt phiên bản/ngữ cảnh như React/Vue/Angular, còn lại là mâu thuẫn thật như obfuscation, time-zone local vs UTC, phụ thuộc plugin). Về PDF export, dòng ở `frameworks` trích nguyên văn:
  > `CONFLICT: Nexus states no runtime dependencies [graph-nexus-installing-installing-graph-nexus], but extra dependencies are included for map mode and PDF export [graph-nexus-installing-using-graph-nexus-with-plain-javascript, graph-nexus-installing-using-graph-nexus-with-webpack].`
  Kiểm tra trang gốc xác nhận mâu thuẫn trực tiếp: [`data/raw/graph-nexus-features-pdf-export.md`](data/raw/graph-nexus-features-pdf-export.md) ghi *"None. The PDF writer is built into Nexus, so there is nothing extra to install, import or load with a script tag."*, còn [`data/raw/graph-nexus-about-security.md`](data/raw/graph-nexus-about-security.md) và [`data/raw/graph-nexus-integrations-third-party-libraries.md`](data/raw/graph-nexus-integrations-third-party-libraries.md) ghi *"requires importing PDFKit and optionally SVG-to-PDFKit"*. (Bài `export.md` tự ý gộp hai vế nên `wiki` chỉ đạt 0,5 ở `q11`.)
- Chi phí index wiki ([`out/index_costs.json`](out/index_costs.json)): 132 lời gọi, 200.875 token vào / 49.559 token ra (\$0,0873).

## 5. Knowledge graph

Tổng đồ thị: **1.431** node, **4.239** cạnh (`deterministic`: 1.242, `llm`: 1.012, `derived`: 1.985).

| Loại node / quan hệ | Số lượng | Lớp |
|---|---:|---|
| Node: `Page` / `Section` / `Symbol` / `Object` | 110 / 11 / 266 / 11 | deterministic |
| Node: `Feature` / `Option` / `Value` / `Method` / `Library` / `Component` / `Event` / `Mode` | 290 / 289 / 197 / 93 / 52 / 48 / 34 / 30 | llm (trừ `Feature` chuẩn hoá) |
| Cạnh: `IN_SECTION` / `NEXT` / `LINKS_TO` / `MENTIONS` / `MEMBER_OF` | 110 / 95 / 347 / 434 / 256 | deterministic |
| Cạnh: `CONFIGURED_BY` / `REQUIRES` / `PART_OF` / `DEFAULT_IS` / `IGNORES` / `ALTERNATIVE_TO` / `INCOMPATIBLE_WITH` / `REPLACED_BY` | 400 / 193 / 142 / 133 / 57 / 55 / 17 / 15 | llm |
| Cạnh: `MENTIONED_IN` / `RELATED` | 1.417 / 568 | derived |

- Tỉ lệ triple bị loại (trên 1.046 triple thô): sai ontology (`relation` ngoài `RELATIONS`) **2,8%** (29), sai evidence **0,5%** (5); 16 `entity_type` lạ được chuẩn hoá về `Feature` theo docstring `extract_triples()` ([`kb/graph_build.py`](kb/graph_build.py)).
- 3 triple hữu ích nhất: `Nexus -[REQUIRES]-> PDFKit` (`[graph-nexus-about-security]`), `bind() -[REPLACED_BY]-> on()` (`[graph-nexus-basics-events-basics]`), `closed groups -[REPLACED_BY]-> lens` (`[graph-nexus-timeline-js-migration]`).
- 1 triple sai lọt qua bộ lọc, và vì sao lọt: `(extents option) -[IGNORES]-> (map mode)` (`[graph-nexus-basics-map-mode]`, evidence *"The extents option is ignored..."*) — bị đảo chiều chủ–tân ngữ nhưng `evidence_ok()` chỉ kiểm tra câu trích dẫn có mặt trong trang.

## 6. GraphRAG

- q11: trang nào lọt vào subgraph? So với top-6 của flat:
  Subgraph 2-hop chạm 47 trang (265 node, 509 cạnh); `textualize` chọn top-6 trang: `graph-nexus-features-pdf-export`, `graph-nexus-features-chart-export`, `graph-nexus-about-security`, `site`, `graph-nexus-features-graph-engine`, `graph-nexus-integrations-third-party-libraries`. Cả `graph` và `flat` đều lấy đủ **3/3 trang gold** (chỉ khác các trang phụ: `flat` lấy `basics-architecture`, `graph-nexus` còn `graph` lấy `site`, `graph-engine`).
- Bỏ hub cut-off thì sao (số node, chất lượng câu trả lời):
  Đồ thị con tăng từ 265 node / 509 cạnh lên **473 node / 1.114 cạnh**; top-6 trang và câu trả lời không đổi nhờ `_edge_score()`, nhưng nhiễu ứng viên tăng gấp đôi.

## 7. Benchmark

Dán bảng chính từ [`out/benchmark.md`](out/benchmark.md) (150 lượt = 6 × 25, 0 lỗi):

| system | accuracy | gold-page recall | latency (s) | LLM calls | tokens in / out | cost / q (USD) | errors |
|---|---|---|---|---|---|---|---|
| closed_book | 34% | 0% | 1.91 | 1.0 | 52 / 47 | 0.0001 | 0 |
| flat | 96% | 93% | 2.45 | 1.0 | 1000 / 83 | 0.0005 | 0 |
| agentic | 98% | 92% | 4.09 | 2.2 | 1876 / 122 | 0.0006 | 0 |
| wiki | 74% | 86% | 2.62 | 1.0 | 1551 / 76 | 0.0007 | 0 |
| graph | 98% | 88% | 2.60 | 1.0 | 2681 / 81 | 0.0012 | 0 |
| hybrid | 96% | 96% | 2.51 | 1.0 | 2795 / 85 | 0.0013 | 0 |

1. Hệ thống thắng ở từng loại câu, và vì sao (1–2 câu cụ thể làm dẫn chứng):
   `agentic` và `graph` đồng dẫn đầu (**98%**). `flat`/`agentic`/`graph`/`hybrid` cùng đạt 100% ở `single_hop` (13), `multi_hop` (4), `cross_component` (3), `unanswerable` (2) và 50% ở `conflict` (`q11`: đều gộp một phía thay vì chỉ rõ mâu thuẫn); ở `aggregation` (2), `agentic` và `graph` đạt **100%** nhờ gom đủ `betweenness` ở `q07` (còn `flat` và `hybrid` đạt 75% vì `flat` bỏ sót `betweenness`). `wiki` đạt 69% `single_hop`, 67% `cross_component`, 50% `aggregation`.
2. Recall có giải thích được accuracy không? Trường hợp recall cao mà vẫn sai:
   Không đủ giải thích: `wiki` đạt 86% recall nhưng chỉ 74% accuracy với 8 câu `recall=1,0` vẫn sai/thiếu (như `q01` trả nhầm `GraphNexus.info()` = 0,0; `q15` làm rơi `1500 world units` = 0,0; `q21` thiếu ≥ 5 ngôn ngữ = 0,5). Ngược lại `q09`/`q10`/`q18` chỉ cần recall 0,5 vẫn đạt 1,0 ở `flat`/`graph`.
3. Điểm hoà vốn của wiki / graph (cách tính và kết quả):
   `wiki` index **\$0,0873**, `graph` index **\$0,1628**. Vì chi phí mỗi câu của `wiki` (\$0,00074) và `graph` (\$0,00120) đều **cao hơn** `flat` (\$0,00053) do context dài hơn, **cả hai không bao giờ hoà vốn bằng tiết kiệm token lúc hỏi**.
4. Kiểm tra tay 5 câu: đồng ý với judge 4/5. Thiên lệch có thể có khi judge cùng model với generator:
   `flat|q07` (0,5), `agentic|q07` (1,0), `graph|q11` (0,5), `wiki|q15` (0,0) đều đồng ý; bất đồng ở `hybrid|q07` (chấm 0,5 vì nêu thêm thông tin đúng `Closeness`/`Degree` ngoài `expected`, trái với `agentic|q07` chấm 1,0). Judge cùng model có thể thiên lệch tự ưu tiên văn phong của mình và thiếu nhất quán với chi tiết đúng ngoài đáp án mẫu.

Giới hạn của kết quả (cỡ mẫu, số lần chạy, giá token có thật hay placeholder):
Cỡ mẫu nhỏ (25 câu), chạy 1 lượt, judge cùng model với generator, giá token theo cấu hình OpenRouter trong `.env`; bootstrap 95% CI (1.000 lần, n=25): `agentic - flat` và `graph - flat` đều **+2,0 pp** `[+0,0, +6,0]` (chứa 0 → chưa đủ bằng chứng vượt trội), còn `wiki - flat` = **−22,0 pp** `[−36,0, −8,0]`. *(Bonus Global Summaries, [`kb/global_rag.py`](kb/global_rag.py): phân cụm Louvain 45 cộng đồng bằng `MODEL_FAST` hết \$0,0083; đo trên `aggregation` đạt 50% — `q07`=1,0, `q21`=0,0.)*

## 8. Khuyến nghị

> *"Với một bộ tài liệu SDK thật của công ty, tôi sẽ chọn **`flat` RAG với `heading_chunks` và tokenizer tách tên API làm mặc định, kết hợp `agentic` hoặc `graph` cho câu hỏi tổng hợp/đa bước**, vì trên corpus này `flat` đạt **96%** accuracy với độ trễ 2,45s, 1 lời gọi LLM và chi phí **\$0,0005/câu** (rẻ hơn 2,4 lần `graph` và không mất phí index). Compiled `wiki` (\$0,0873) chỉ nên dùng để kiểm tra mâu thuẫn tài liệu qua `_lint.md`, không nên thay thế chunk gốc lúc hỏi vì nén tóm tắt làm accuracy giảm còn **74%**."*
