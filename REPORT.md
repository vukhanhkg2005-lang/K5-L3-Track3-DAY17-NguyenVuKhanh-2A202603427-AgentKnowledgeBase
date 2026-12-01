# Báo cáo Lab Day 17 — Agent Knowledge Base

**Họ tên:** Nguyễn Vũ Khánh · **MSSV:** 2A202603427 · **Provider / model:** `LLM_PROVIDER=openai` (OpenRouter), `MODEL_STRONG=openai/gpt-4.1-mini`, `MODEL_FAST=google/gemini-2.5-flash-lite`

## 0. Đọc repo (mục 0.1)

1. **Công bằng benchmark & cộng dồn token ([`kb/llm.py`](kb/llm.py)):** Mọi hệ thống gọi cùng `llm.chat()` với `MODEL_STRONG`, `ANSWER_SYSTEM` và `max_tokens=500` trong `generate()`, chỉ khác `context`. Khi chạy song song qua `imap()`/`pmap()`, mỗi worker dùng `threading.local()` (`_local.usage`) rồi cộng dồn vào `parent` qua `threading.Lock()` (`_merge`). Cache hit trong `out/cache/llm_cache.jsonl` vẫn phát lại `sec` gốc (`latency = max(latency_s, llm_seconds)`).
2. **Metadata trang ([`kb/crawl.py`](kb/crawl.py)):** Front-matter gồm `url`, `title`, `section`, `prev`, `next`, `links`, `symbols`. `links`/`next` dùng ở [`kb/agentic_rag.py`](kb/agentic_rag.py) (`tool_follow_links`); toàn bộ `section`, `next`, `links`, `symbols` dùng để dựng lớp deterministic trong [`kb/graph_build.py`](kb/graph_build.py).
3. **Loại câu hỏi ([`data/questions.json`](data/questions.json), 25 câu):** `single_hop` (13), `multi_hop` (4), `cross_component` (3), `aggregation` (2), `unanswerable` (2), `conflict` (1). Dự đoán ban đầu: `flat` dễ hụt ở `multi_hop`, `cross_component`, `conflict`.

## 1. Khám phá corpus

| Section | Số trang | Section | Số trang |
|---|---:|---|---:|
| `timeline-js` | 24 | `best-practices` | 7 |
| `timeline-react` | 21 | `integrations` | 6 |
| `examples` | 13 | `about` | 5 |
| `features` | 12 | `graph-nexus` | 3 |
| `installing` | 10 | `site` | 1 |
| `basics` | 8 | **Tổng** | **110** |

- **Ngắn nhất / dài nhất:** `examples-teammessages` (105 ký tự) · `graph-nexus-timeline-js-api` (41.246 ký tự).
- **Cặp gần trùng:** 16 cặp (`timeline-react-*` ↔ `timeline-js-*`, Jaccard shingle 5 từ ≥ 0,5).
- **Top symbol (số trang):** `Chart.load` (12), `Chart.layout` (10), `Chart.foreground` (8), `Chart.expand` / `Chart.options` / `Chart.merge` / `Chart.setProperties` / `Graph.neighbours` (6).
- **Nhận xét:** Corpus có trùng lặp lớn giữa `timeline-js` và `timeline-react` làm loãng top-k BM25, nhiều trang API dài (> 14K–41K ký tự), thông tin ràng buộc rải nhiều trang (`3d-view` + `map-mode`), và có mâu thuẫn giữa trang tính năng (`pdf-export`) với trang kiến trúc/bảo mật (`security`, `third-party-libraries`).

## 2. Chunking, BM25, flat RAG

- `fixed_chunks`: 499 chunks (trung vị 1.200 ký tự, tối đa 1.200) · `heading_chunks`: **812 chunks** (trung vị 389 ký tự, tối đa 2.581; **0 chunk cắt giữa code fence** — chỉ còn 1 khối code fence JS nguyên khối ở `plain-javascript#5` dài 2.581 ký tự được giữ nguyên để không làm hỏng dấu ```` ``` ````, các bảng/văn bản dài khác đều tách `<= 2.000`).
- Top-6 gold-page recall trên 23 câu trả lời được: `fixed` đạt **0,920** (19/23 đủ gold), `heading` đạt **0,935** (20/23 đủ gold).

| Câu | Loại | Gold pages | `fixed` top-6 | `heading` top-6 |
|---|---|---|---|---|
| `q01` | `single_hop` | `webgl` | Đủ (1,00) | Đủ (1,00) |
| `q04` | `single_hop` | `combos`, `layout-basics` | Đủ (1,00) | Đủ (1,00) |
| `q06` | `multi_hop` | `self-links`, `graph-centrality` | Đủ (1,00) | Đủ (1,00) |
| `q09` | `cross_component` | `map-mode`, `combos` | Thiếu `combos` (0,50) | Thiếu `combos` (0,50) |
| `q10` | `cross_component` | `3d-view`, `map-mode` | Thiếu `map-mode` (0,50) | Thiếu `map-mode` (0,50) |
| `q11` | `conflict` | `pdf-export`, `security`, `third-party-libraries` | Thiếu `pdf-export` (0,67) | **Đủ 3/3 (1,00)** |
| `q14` | `cross_component` | `timeline-react-migration`, `timeline-js-migration` | Đủ (1,00) | Đủ (1,00) |
| `q18` | `multi_hop` | `deprecation-process`, `upgrading` | Thiếu `upgrading` (0,50) | Thiếu `upgrading` (0,50) |

- **Breadcrumb & tokenizer:** Breadcrumb (`Title > H2 > H3`) giữ chủ ngữ cho mục ngắn như `PDF Export > Dependencies` (giúp `heading` kéo đúng `pdf-export` ở `q11`), còn tokenizer tách `camelCase`/`dotted.names` giúp khớp cả tên API (`GraphNexus.webGLSupport`) lẫn từ khoá tự nhiên.

## 3. Agentic loop

| Câu | Số bước | Chuỗi hành động | Dừng vì |
|---|---:|---|---|
| `q01` (bước 1) | 1 | `answer()` | `sufficient=True` ngay sau `tool_search` đầu |
| `q07` (đa bước) | 3 | `search("centrality measures")` (+2) → `search("Degree centrality link direction")` (+2) → lặp (+0) | Kẹt (`added=0`), `sufficient=False` |
| `q24` (unanswerable) | 3 | `search("Nexus commercial license cost")` (+3) → `search("... per developer seat")` (+1) → lặp (+0) | Kẹt (`added=0`), `sufficient=False` |
| `q25` (unanswerable) | 2 | `search("install Nexus Svelte")` (+1) → lặp (+0) | Kẹt (`added=0`), `sufficient=False` |

*(Ghi chú thực tế: `MODEL_FAST` dừng ở bước 1 trên 22/25 câu và chỉ chọn `search` ở `q07`, `q24`, `q25`, chưa kích hoạt `follow_links`.)*
- **Chi phí so với `flat` (25 câu):** `flat` hết 25 lời gọi (24.989 in / 2.071 out; \$0,0005/câu), `agentic` hết **55 lời gọi** (trung bình 2,2/câu; 46.902 in / 3.050 out; \$0,0006/câu). Thêm 2 lượt `search` ở `q07` giúp tìm thấy `betweenness`, nâng điểm từ 0,5 lên 1,0.

## 4. Compiled wiki

- **Near-duplicate:** 16 cặp `timeline-react-*` → `timeline-js-*`.
- **Phân tích `_lint.md` & mâu thuẫn PDF export:**
  - Bộ đếm cú pháp sau khi sửa [`kb/compile_wiki.py`](kb/compile_wiki.py) chỉ đếm dòng bắt đầu bằng `CONFLICT:` cho **21 dòng** trong `data/wiki/_lint.md` (khớp [`out/index_costs.json`](out/index_costs.json)). Tuy nhiên, không phải cả 21 dòng đều là mâu thuẫn thật: 1 dòng bị cắt dở ở `frameworks` (*"The default size and automatic resize behavior depends on"*), và ~10 dòng thực chất là khác biệt ngữ cảnh/phiên bản (như React 17+ vs Vue 3 vs Angular 15+, Node LTS vs Webpack Node 5+, trình duyệt cũ cần Promise polyfill, hoặc `"no contradictory claim found"` ở `styling-fonts`). Các mâu thuẫn/lệch chuẩn đáng kể gồm obfuscation Core Nexus vs Timeline, hiển thị local time vs UTC ở `time`/`timeline-component`, WebGL mặc định vs `'auto'`, và phụ thuộc plugin ở core vs tính năng mở rộng.
  - Về **PDF export**, đối chiếu trực tiếp trang gốc cho thấy mâu thuẫn rõ ràng: [`data/raw/graph-nexus-features-pdf-export.md`](data/raw/graph-nexus-features-pdf-export.md) (mục `Dependencies`) viết *"None. The PDF writer is built into Nexus, so there is nothing extra to install, import or load with a script tag."*, trong khi [`data/raw/graph-nexus-about-security.md`](data/raw/graph-nexus-about-security.md) (*"Using PDF chart export requires importing PDFKit and optionally SVG-to-PDFKit as third-party plugins"*) và [`data/raw/graph-nexus-integrations-third-party-libraries.md`](data/raw/graph-nexus-integrations-third-party-libraries.md) (*"PDF export uses PDFKit and can also use SVG-to-PDFKit"*) lại nêu cần thư viện ngoài. Trong `_lint.md`, dòng ở `frameworks` (*"Nexus states no runtime dependencies [graph-nexus-installing-installing-graph-nexus], but extra dependencies are included for map mode and PDF export [graph-nexus-installing-using-graph-nexus-with-plain-javascript, graph-nexus-installing-using-graph-nexus-with-webpack]"*) và `dependencies-security` (*core không dependency vs PDFKit/Leaflet*) chỉ phản ánh gián tiếp mâu thuẫn này, còn `export.md` lại gộp *"built-in PDF writer ... relies on PDFKit"*, nên `wiki` chỉ đạt 0,5 ở `q11`.
- **Chi phí index wiki:** [`out/index_costs.json`](out/index_costs.json) ghi **132** lời gọi, **200.875** token vào / **49.559** ra, 529,5s, **\$0,0873**.

## 5. Knowledge graph

Tổng đồ thị: **1.431 node**, **4.239 cạnh** (`deterministic`: 1.242, `llm`: 1.012, `derived`: 1.985).

| Node type | Số lượng | Lớp | Relation | Số lượng | Lớp |
|---|---:|---|---|---:|---|
| `Feature` / `Option` / `Symbol` | 290 / 289 / 266 | det + llm | `IN_SECTION`/`NEXT`/`LINKS_TO`/`MENTIONS`/`MEMBER_OF` | 110 / 95 / 347 / 434 / 256 | deterministic |
| `Value` / `Page` / `Method` | 197 / 110 / 93 | det + llm | `CONFIGURED_BY`/`REQUIRES`/`PART_OF`/`DEFAULT_IS` | 400 / 193 / 142 / 133 | llm |
| `Library`/`Component`/`Event`/`Mode`/`Section`/`Object` | 52/48/34/30/11/11 | det + llm | `IGNORES`/`ALTERNATIVE_TO`/`INCOMPATIBLE_WITH`/`REPLACED_BY` | 57 / 55 / 17 / 15 | llm |
| | | | `MENTIONED_IN` / `RELATED` | 1.417 / 568 | derived |

- **Tỉ lệ lọc (1.046 triple thô):** loại vì sai `relation` ngoài `RELATIONS`: **29 (2,8%)**; loại vì sai `evidence`: **5 (0,5%)**; 16 `entity_type` lạ được chuẩn hoá về `Feature` đúng theo docstring của `extract_triples()` trong [`kb/graph_build.py`](kb/graph_build.py).
- **3 triple hữu ích:** `Nexus -[REQUIRES]-> PDFKit` (`[graph-nexus-about-security]`), `bind() -[REPLACED_BY]-> on()` (`[graph-nexus-basics-events-basics]`), `closed groups -[REPLACED_BY]-> lens` (`[graph-nexus-timeline-js-migration]`).
- **1 triple sai lọt lưới:** `(extents option) -[IGNORES]-> (map mode)` (`[graph-nexus-basics-map-mode]`, evidence *"The extents option is ignored..."*) — bị **đảo chiều** chủ–tân ngữ vì `evidence_ok()` chỉ kiểm tra câu trích dẫn có mặt trong trang.

## 6. GraphRAG

- **q11:** Seed gồm `ent:pdf export`, `ent:export`, `ent:nexus` + 3 trang BM25; subgraph 2-hop có **265 node, 509 cạnh** (47 trang), `textualize` chọn top-6 trang (đủ **3/3 trang gold** như `flat`, khác ở trang phụ `site` và `graph-engine`).
- **Bỏ hub cut-off (`HUB_DEGREE=40` → không giới hạn) trên `q11`:** Subgraph phình lên **473 node, 1.114 cạnh** (gấp 2,2 lần). Top-6 trang và câu trả lời giữ nguyên nhờ `_edge_score()`, nhưng nhiễu ứng viên tăng mạnh.

## 7. Benchmark

Bảng tổng hợp từ [`out/benchmark.md`](out/benchmark.md) (đủ 6 hệ thống × 25 câu = 150 lượt trong `out/bench_results.jsonl`, 0 lỗi; `wiki` vừa được chạy lại đủ 25 câu trên bản `data/wiki/` và `kb/chunking.py` cuối cùng, còn `flat`/`agentic`/`graph`/`hybrid` giữ kết quả chạy thực trước đó vì hai chunk chỉnh lại của `heading_chunks` không ảnh hưởng tới truy hồi top-6 trên 25 câu):

| system | accuracy | gold-page recall | latency (s) | LLM calls | tokens in / out | cost / q (USD) | errors |
|---|---|---|---|---|---|---|---|
| closed_book | 34% | 0% | 1.91 | 1.0 | 52 / 47 | 0.0001 | 0 |
| flat | 96% | 93% | 2.45 | 1.0 | 1000 / 83 | 0.0005 | 0 |
| agentic | 98% | 92% | 4.09 | 2.2 | 1876 / 122 | 0.0006 | 0 |
| wiki | 74% | 86% | 2.62 | 1.0 | 1551 / 76 | 0.0007 | 0 |
| graph | 98% | 88% | 2.60 | 1.0 | 2681 / 81 | 0.0012 | 0 |
| hybrid | 96% | 96% | 2.51 | 1.0 | 2795 / 85 | 0.0013 | 0 |

Theo loại câu: `flat`/`agentic`/`graph`/`hybrid` đạt **100%** ở `single_hop` (13), `multi_hop` (4), `cross_component` (3), `unanswerable` (2), **50%** ở `conflict` (`q11`); ở `aggregation` (2), `agentic` và `graph` đạt **100%**, `flat` và `hybrid` đạt **75%**. `wiki` đạt **69%** `single_hop`, **100%** `multi_hop` & `unanswerable`, **67%** `cross_component`, **50%** `aggregation` & `conflict`.

1. **Thắng theo loại câu:** `agentic` và `graph` đồng dẫn đầu (**98%**). `graph` vượt `flat` ở `q07` (1,0 vs 0,5) nhờ gom đủ triple của các độ đo centrality; `agentic` thắng `q07` nhờ tìm bổ sung `betweenness`. Ở `q11` (`conflict`), cả 5 hệ thống chỉ đạt **0,5** vì model tự dung hoà thay vì nêu rõ hai nguồn trái nhau. `closed_book` đạt 34% do suy đoán được một số API tương tự thư viện vẽ đồ thị thực tế nhưng bịa trên `q24`, `q25`.
2. **Recall vs Accuracy:** Recall cao chưa chắc đúng: `wiki` có recall **86%** nhưng accuracy chỉ **74%** với 8 câu `recall = 1,0` nhưng điểm < 1,0 — ví dụ `q01` (0,0 do bài wiki không giữ tên hàm `GraphNexus.webGLSupport()` nên trả nhầm `GraphNexus.info()`), `q15` (0,0 do làm rơi thông số `1500 world units`), `q16` (0,5), `q21` (0,5 do chỉ liệt kê 3 ngôn ngữ thay vì ≥ 5), `q22` (0,5). Ngược lại `q09`/`q10`/`q18` chỉ cần recall 0,5 vẫn đạt 1,0 ở `flat`/`graph`.
3. **Điểm hoà vốn:** `wiki` index **\$0,0873**, `graph` index **\$0,1628**. Chi phí mỗi câu của `wiki` (\$0,00074) và `graph` (\$0,00120) đều **cao hơn** `flat` (\$0,00053) do context dài hơn (1.551–2.681 vs 1.000 token), nên **không bao giờ hoà vốn qua tiết kiệm token lúc hỏi**; lợi ích chỉ nằm ở độ chính xác (+2 pp của `graph` so với `flat`).
4. **Kiểm tra tay 5 câu của judge:** `flat|q07` (0,5: đồng ý), `agentic|q07` (1,0: đồng ý), `hybrid|q07` (0,5: **không đồng ý** — trả lời đúng cả `PageRank`, `Betweenness`, `EigenCentrality`, `Closeness`, `Degree` nhưng bị trừ điểm vì nêu thêm thông tin đúng ngoài `expected`, trái với cách chấm `agentic|q07`), `graph|q11` (0,5: đồng ý), `wiki|q15` (0,0: đồng ý). **Đồng ý: 4/5 (80%)**. Judge cùng model có thể thiên lệch và thiếu nhất quán khi đáp án có chi tiết đúng ngoài đáp án mẫu.
5. **Bootstrap 95% CI (1.000 lần, `seed=42`, n=25):** `flat - closed_book`: **+62,0 pp** `[+48,0, +76,0]`; `graph - wiki`: **+24,0 pp** `[+10,0, +40,0]`; `wiki - flat`: **−22,0 pp** `[−36,0, −8,0]`; `agentic - flat` và `graph - flat`: **+2,0 pp** `[+0,0, +6,0]` (chứa 0 → chưa đủ bằng chứng vượt trội). **Giới hạn:** cỡ mẫu nhỏ (25 câu), chạy 1 lượt, judge cùng model với generator, giá token theo cấu hình OpenRouter trong `.env`.

## Bonus — Nhóm khó & Global Summaries (Louvain)

- **Nhóm `multi_hop + cross_component + conflict` (8 câu):** `flat`, `agentic`, `graph`, `hybrid` cùng đạt **93,8%**, `wiki` **81,2%**, `closed_book` **43,8%** (không đạt mốc +15 pp cho bonus Graph).
- **Global Summaries ([`kb/global_rag.py`](kb/global_rag.py)):** Phân cụm Louvain tạo **45 cộng đồng** (index `MODEL_FAST`: 45 lượt gọi, **\$0,0083**). Đánh giá trên `aggregation`: `q07` đạt **1,0** (vượt `flat`/`hybrid`), `q21` đạt **0,0** (tóm tắt cộng đồng ≤ 180 từ làm mất danh sách 17 ngôn ngữ chi tiết) → **50%**.

## 8. Khuyến nghị

> *"Với một bộ tài liệu SDK thật của công ty, tôi sẽ chọn **`flat` RAG với `heading_chunks` và tokenizer tách tên API làm mặc định, chỉ bật `agentic` hoặc `graph` cục bộ cho câu hỏi đa phần/tổng hợp**, vì trên corpus này `flat` đạt **96%** accuracy, độ trễ 2,45s, chỉ 1 lời gọi LLM và chi phí **\$0,0005/câu** (thấp hơn ~2,4 lần `graph` và không mất chi phí index). Compiled `wiki` rất hữu ích để rà soát mâu thuẫn tài liệu qua `_lint.md` (21 cảnh báo cú pháp), nhưng không nên thay thế chunk gốc lúc hỏi vì việc nén tóm tắt làm tụt accuracy xuống **74%**."*
