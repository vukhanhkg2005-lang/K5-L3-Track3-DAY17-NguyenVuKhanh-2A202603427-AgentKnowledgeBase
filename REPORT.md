# Báo cáo Lab Day 17 — Agent Knowledge Base

**Họ tên:** Nguyễn Vũ Khánh · **MSSV:** 2A202603427 · **Provider / model:** `LLM_PROVIDER=openai` (OpenRouter), `MODEL_STRONG=openai/gpt-4.1-mini`, `MODEL_FAST=google/gemini-2.5-flash-lite`

## 0. Đọc repo (mục 0.1)

1. **Công bằng benchmark & cộng dồn token đa luồng (`kb/llm.py`):** Mọi hệ thống (`flat`, `agentic`, `wiki`, `graph`, `hybrid`, `closed_book`) đều gọi cùng hàm `llm.chat()` với cùng `MODEL_STRONG`, cùng `ANSWER_SYSTEM` và `max_tokens=500` trong `generate()`; chỉ phần `context` đầu vào thay đổi. Khi chạy song song qua `llm.imap()` / `pmap()`, mỗi worker dùng biến cục bộ theo thread (`threading.local()` `_local.usage`), chạy xong gọi `reset_usage()` rồi cộng dồn vào `parent` dưới khoá `threading.Lock()` (`_merge`). Cache hit trong `out/cache/llm_cache.jsonl` vẫn phát lại `sec` gốc (`latency = max(latency_s, llm_seconds)`).
2. **Metadata trang trong `data/raw/` (`kb/crawl.py`):** Mỗi trang có front-matter gồm `url`, `title`, `section`, `prev`, `next`, `links`, `symbols` (kèm `slug` và `markdown` khi `read_page()` đọc lại). `prev`/`next`/`links`/`symbols` dùng ở: `agentic_rag.py` (`tool_follow_links` đọc `links` và `next`), và `graph_build.py` (lớp deterministic tạo cạnh `IN_SECTION`, `NEXT`, `LINKS_TO`, `MENTIONS`, `MEMBER_OF`).
3. **Các loại câu hỏi trong `data/questions.json` (25 câu):** `single_hop` (13), `multi_hop` (4), `cross_component` (3), `aggregation` (2), `unanswerable` (2), `conflict` (1). Dự đoán ban đầu: `flat` RAG dễ thua ở `multi_hop`, `cross_component` và `conflict` vì top-6 chunk một lượt dễ thiếu trang thứ hai hoặc bỏ qua trang đối lập.

## 1. Khám phá corpus

| Section | Số trang | Section | Số trang |
|---|---:|---|---:|
| `timeline-js` | 24 | `best-practices` | 7 |
| `timeline-react` | 21 | `integrations` | 6 |
| `examples` | 13 | `about` | 5 |
| `features` | 12 | `graph-nexus` | 3 |
| `installing` | 10 | `site` | 1 |
| `basics` | 8 | **Tổng** | **110** |

- **Trang ngắn nhất / dài nhất:** `examples-teammessages` (105 ký tự) · `graph-nexus-timeline-js-api` (41.246 ký tự).
- **Số cặp gần trùng:** 16 cặp (Jaccard shingle 5 từ ≥ 0,5 khác section), toàn bộ là `graph-nexus-timeline-react-*` ↔ `graph-nexus-timeline-js-*`.
- **Top symbol (số trang xuất hiện):** `Chart.load` (12), `Chart.layout` (10), `Chart.foreground` (8), `Chart.expand` / `Chart.options` / `Chart.merge` / `Chart.setProperties` / `Graph.neighbours` (6).
- **Nhận xét:** Corpus có độ trùng lặp cao giữa `timeline-js` và `timeline-react` (dễ làm loãng top-k chunk của BM25), các trang API rất dài (> 14K–41K ký tự, cắt cố định dễ đứt ngữ cảnh), kiến thức ràng buộc chéo rải nhiều trang (như `3d-view` + `map-mode`, `self-links` + `graph-centrality`), và chứa mâu thuẫn giữa trang tính năng (`pdf-export` nói built-in không dependency) với trang kiến trúc/bảo mật (`security`, `third-party-libraries` nói dùng `PDFKit`).

## 2. Chunking, BM25, flat RAG

- `fixed_chunks`: 499 chunks (trung vị 1.200 ký tự, tối đa 1.200) · `heading_chunks`: 811 chunks (trung vị 388 ký tự, tối đa 3.577).
- So sánh top-6 gold-page recall trên toàn bộ **23 câu trả lời được**: `fixed` đạt **0,920** (19/23 câu đủ 100% trang gold), `heading` đạt **0,935** (20/23 câu đủ 100% trang gold). Một số câu tiêu biểu:

| Câu hỏi | Loại | Gold pages | `fixed` top-6 có đủ gold? | `heading` top-6 có đủ gold? |
|---|---|---|---|---|
| `q01` | `single_hop` | `graph-nexus-integrations-webgl` | Có (1,00) | Có (1,00) |
| `q04` | `single_hop` | `combos`, `layout-basics` | Có (1,00) | Có (1,00) |
| `q06` | `multi_hop` | `self-links`, `graph-centrality` | Có (1,00) | Có (1,00) |
| `q09` | `cross_component` | `map-mode`, `combos` | Thiếu `combos` (0,50) | Thiếu `combos` (0,50) |
| `q10` | `cross_component` | `3d-view`, `map-mode` | Thiếu `map-mode` (0,50) | Thiếu `map-mode` (0,50) |
| `q11` | `conflict` | `pdf-export`, `security`, `third-party-libraries` | Thiếu `pdf-export` (0,67) | **Có đủ cả 3 (1,00)** |
| `q14` | `cross_component` | `timeline-react-migration`, `timeline-js-migration` | Có (1,00) | Có (1,00) |
| `q18` | `multi_hop` | `deprecation-process`, `upgrading` | Thiếu `upgrading` (0,50) | Thiếu `upgrading` (0,50) |

- **Vai trò breadcrumb và tokenizer:** Breadcrumb (`Title > H2 > H3`) gắn lại ngữ cảnh phân cấp vào từng section ngắn nên các mục như `PDF Export > Dependencies` không bị mất chủ ngữ khi tách khỏi trang gốc; nhờ đó ở `q11`, `heading` kéo được đúng `graph-nexus-features-pdf-export` vào top-6 trong khi `fixed` bỏ sót. Tokenizer tách `camelCase` và `dotted.names` (vd. `GraphNexus.webGLSupport` → `graphnexus.webglsupport`, `graphnexus`, `webglsupport`, `web`, `gl`, `support`) giúp khớp cả tên hàm chính xác lẫn câu hỏi bằng ngôn ngữ tự nhiên ("WebGL support").

## 3. Agentic loop

| Câu | Số bước | Chuỗi hành động | Dừng vì |
|---|---:|---|---|
| `q01` (dừng bước 1) | 1 | `answer()` | `sufficient=True` ngay sau `tool_search` ban đầu |
| `q07` (đa bước) | 3 | `search("centrality measures")` (+2) → `search("Degree centrality link direction")` (+2) → lặp truy vấn cũ (+0) | Kẹt (`added=0`), `sufficient=False` |
| `q24` (unanswerable) | 3 | `search("Nexus commercial license cost")` (+3) → `search("... per developer seat")` (+1) → lặp lại (+0) | Kẹt (`added=0`), `sufficient=False` |
| `q25` (unanswerable) | 2 | `search("install Nexus Svelte")` (+1) → lặp lại (+0) | Kẹt (`added=0`), `sufficient=False` |

*(Ghi chú: với `MODEL_FAST=google/gemini-2.5-flash-lite`, judge chỉ gọi thêm bước ở `q07`, `q24`, `q25` và luôn chọn `search` chứ chưa từng chọn `follow_links` hay `open_page`; 22/25 câu còn lại judge kết luận `sufficient=True` ngay bước 1.)*

- **Chi phí so với `flat` trên 25 câu:** `flat` dùng **25** lời gọi LLM (24.989 token vào / 2.071 token ra; \$0,0005/câu), còn `agentic` dùng **55** lời gọi (+30 lời gọi judge `fast`, trung bình 2,2 lời gọi/câu; 46.902 token vào / 3.050 token ra; \$0,0006/câu). Ở `q07`, thêm 2 lượt `search` giúp lấy được đoạn `betweenness` nên `agentic` đạt 1,0 thay vì 0,5 như `flat`.

## 4. Compiled wiki

- **Near-duplicate:** tìm được **16** cặp `timeline-react-*` → `timeline-js-*`.
- **Mâu thuẫn tìm được trong `data/wiki/_lint.md` (18 dòng CONFLICT):**
  - Trích nguyên văn từ mục `dependencies-security`:
    > `CONFLICT: Nexus core has no runtime dependencies and requires no third-party libraries [graph-nexus-about-security][graph-nexus-basics-architecture][graph-nexus-integrations-third-party-libraries] vs Nexus requires Leaflet for Map mode and PDFKit (optionally SVG-to-PDFKit) for PDF chart export when those features are used [graph-nexus-about-security][graph-nexus-integrations-third-party-libraries].`
  - Ngoài ra ở `frameworks`: `CONFLICT: Nexus states no runtime dependencies [graph-nexus-installing-installing-graph-nexus], but extra dependencies are included for map mode and PDF export [graph-nexus-installing-using-graph-nexus-with-plain-javascript, graph-nexus-installing-using-graph-nexus-with-webpack].`
  - **Kiểm tra trên trang gốc:** `data/raw/graph-nexus-features-pdf-export.md` (mục `## Dependencies`) viết *"None. The PDF writer is built into Nexus, so there is nothing extra to install, import or load with a script tag."*, còn `data/raw/graph-nexus-about-security.md` và `data/raw/graph-nexus-integrations-third-party-libraries.md` lại ghi *"PDF export uses PDFKit and can also use SVG-to-PDFKit"* / *"requires importing PDFKit"*. Lưu ý: ở lần biên dịch đầu, model mạnh tự động dung hoà hai phát biểu thành một câu mượt; chỉ sau khi thêm nhắc nhở không tự gộp ý trái chiều vào prompt, wiki mới giữ rõ hai phía và sinh dòng `CONFLICT:` (dù trang `export.md` vẫn gộp ý *"built-in PDF writer ... relies on PDFKit"* nên `wiki --ask` trên `q11` vẫn chưa nhấn mạnh mâu thuẫn hoàn toàn).
- **Chi phí index wiki (`out/index_costs.json`):** **132** lời gọi (110 `fast` + 22 `strong`), **200.917** token vào / **49.060** token ra, 491,7s LLM, **\$0,0866**.

## 5. Knowledge graph

Tổng đồ thị đầy đủ: **1.431 node**, **4.239 cạnh** (`deterministic`: 1.242, `llm`: 1.012, `derived`: 1.985).

| Node type | Số lượng | Lớp | Relation | Số lượng | Lớp |
|---|---:|---|---|---:|---|
| `Feature` | 290 | deterministic / llm | `IN_SECTION`, `NEXT`, `LINKS_TO`, `MENTIONS`, `MEMBER_OF` | 110 / 95 / 347 / 434 / 256 | deterministic |
| `Option` | 289 | llm | `CONFIGURED_BY`, `REQUIRES`, `PART_OF`, `DEFAULT_IS` | 400 / 193 / 142 / 133 | llm |
| `Symbol` | 266 | deterministic | `IGNORES`, `ALTERNATIVE_TO`, `INCOMPATIBLE_WITH`, `REPLACED_BY` | 57 / 55 / 17 / 15 | llm |
| `Value` / `Page` / `Method` | 197 / 110 / 93 | llm / det / llm | `MENTIONED_IN` | 1.417 | derived |
| `Library` / `Component` / `Event` / `Mode` / `Section` / `Object` | 52 / 48 / 34 / 30 / 11 / 11 | llm / det | `RELATED` | 568 | derived |

- **Tỉ lệ triple bị loại (trên 1.046 triple thô từ LLM):** sai ontology (`relation` ngoài `RELATIONS`): **29/1.046 (2,8%)**; sai evidence: **5/1.046 (0,5%)**; 16 triple có `entity_type` lạ được chuẩn hoá về `Feature`. Tổng giữ lại: **1.012** triple.
- **3 triple hữu ích nhất:**
  1. `Nexus -[REQUIRES]-> PDFKit` (`[graph-nexus-about-security]`) — bắt được phụ thuộc PDFKit cho xuất PDF.
  2. `bind() -[REPLACED_BY]-> on()` (`[graph-nexus-basics-events-basics]`) — nêu rõ API cũ bị thay thế.
  3. `closed groups -[REPLACED_BY]-> lens` (`[graph-nexus-timeline-js-migration]`) — trả lời trực tiếp câu hỏi migration `q13`.
- **1 triple sai lọt qua bộ lọc:** `(extents option) -[IGNORES]-> (map mode)` (`[graph-nexus-basics-map-mode]`, evidence: *"The extents option is ignored and Nexus always generates the on-screen view"*). Quan hệ bị **đảo chiều** (đúng ra `map mode -[IGNORES]-> extents option`), nhưng `evidence_ok()` chỉ kiểm tra câu trích dẫn có mặt trong trang gốc chứ không kiểm tra hướng chủ–tân ngữ của quan hệ.

## 6. GraphRAG

- **q11 (mâu thuẫn PDF):** Seed lấy `ent:pdf export`, `ent:export`, `ent:nexus` + 3 trang BM25 (`third-party-libraries`, `about-security`, `basics-architecture`). Subgraph 2-hop có **265 node, 509 cạnh** (47 trang được chạm tới); `textualize` chọn top-6 trang: `graph-nexus-features-pdf-export`, `graph-nexus-features-chart-export`, `graph-nexus-about-security`, `site`, `graph-nexus-features-graph-engine`, `graph-nexus-integrations-third-party-libraries`. So với top-6 của `flat`: cả hai đều đưa được **3/3 trang gold** vào ngữ cảnh (khác nhau ở các trang phụ trợ: `flat` lấy `basics-architecture`, `graph-nexus`, còn `graph` kéo thêm `site` và `graph-engine` qua entity `Nexus`).
- **Thử nghiệm bỏ hub cut-off (`HUB_DEGREE=40` → không giới hạn) trên `q11`:** Subgraph phình từ **265 node / 509 cạnh** lên **473 node / 1.114 cạnh** (gấp 2,2 lần cạnh). Trên `q11`, top-6 trang giữ nguyên và câu trả lời không đổi nhờ cơ chế xếp hạng `_edge_score` của `textualize()`, nhưng việc duyệt qua hub (`Nexus`, `site`, `Chart`) làm tăng mạnh nhiễu ứng viên và chi phí duyệt đồ thị.

## 7. Benchmark

Bảng chính từ `out/benchmark.md` (25 câu · generator = `openai/gpt-4.1-mini` · judge = cùng model, không tính chi phí judge · giá ghi nhận: strong `0.4 / 1.6`, fast `0.1 / 0.4` USD/1M token):

| system | accuracy | gold-page recall | latency (s) | LLM calls | tokens in / out | cost / q (USD) | errors |
|---|---|---|---|---|---|---|---|
| closed_book | 34% | 0% | 1.91 | 1.0 | 52 / 47 | 0.0001 | 0 |
| flat | 96% | 93% | 2.45 | 1.0 | 1000 / 83 | 0.0005 | 0 |
| agentic | 98% | 92% | 4.09 | 2.2 | 1876 / 122 | 0.0006 | 0 |
| wiki | 78% | 91% | 2.17 | 1.0 | 2153 / 69 | 0.0010 | 0 |
| graph | 98% | 88% | 2.60 | 1.0 | 2681 / 81 | 0.0012 | 0 |
| hybrid | 96% | 96% | 2.51 | 1.0 | 2795 / 85 | 0.0013 | 0 |

Accuracy theo loại câu: `closed_book` đạt 38% (`single_hop` n=13), 38% (`multi_hop` n=4), 67% (`cross_component` n=3), 0% (`aggregation` n=2, `conflict` n=1, `unanswerable` n=2). `flat` / `agentic` / `graph` / `hybrid` đều đạt **100%** ở `single_hop`, `multi_hop`, `cross_component`, `unanswerable`, và **50%** ở `conflict`; khác biệt duy nhất là `aggregation` (`agentic` và `graph` đạt **100%**, `flat` và `hybrid` đạt **75%**). `wiki` đạt 85% `single_hop`, 100% `multi_hop` và `unanswerable`, nhưng tụt ở `cross_component` (33%) và `aggregation` (50%).

1. **Hệ thống thắng theo loại câu:** `agentic` và `graph` đồng hạng nhất (**98%**). `graph` thắng `flat` trên `aggregation` (`q07`: 1,0 vs 0,5) nhờ triple có cấu trúc gom đủ các độ đo centrality (`PageRank`, `betweenness`, `eigencentrality`). `agentic` thắng `flat` trên `q07` nhờ gọi thêm bước `search` để lấy đoạn `betweenness`. Ở `conflict` (`q11`), cả 5 hệ thống retrieval đều đạt **0,5** vì dù có cả trang `pdf-export` và `security`/`third-party-libraries` trong ngữ cảnh, `gpt-4.1-mini` vẫn cố dung hoà *"built-in writer relies on PDFKit"* thay vì chỉ ra mâu thuẫn. Ở `closed_book`, model vẫn đạt 34% (đoán đúng `q03`, `q04`, `q10`, `q17`, `q19`) vì SDK hư cấu *Graph Nexus* phỏng theo cấu trúc API phổ biến của thư viện đồ thị thực tế (nhưng đoán sai `q09` và hoàn toàn bịa trên `q24`, `q25`).
2. **Recall vs Accuracy:** Recall cao **không đảm bảo** accuracy cao. `wiki` đạt recall **91%** nhưng accuracy chỉ **78%** — điển hình là các câu `recall = 1,0` nhưng sai/thiếu: `q15` (`wiki` đạt 0,0 do bài viết tổng hợp bỏ sót giá trị `1500 world units` nên generator từ chối trả lời), `q08` (0,5 do thiếu chi tiết *"the map is not drawn"*), `q21` (0,5 do bài wiki chỉ trích 3 ngôn ngữ thay vì ≥ 5 ngôn ngữ như trang gốc). Ngược lại ở `q09`/`q10`/`q18`, `flat` và `graph` có khi chỉ đạt recall 0,5 nhưng vẫn đạt 1,0 vì thông tin đủ nằm trên 1 trang chính.
3. **Điểm hoà vốn:** Chi phí index: `wiki` = **\$0,0866**, `graph` = **\$0,1628**. Chi phí mỗi câu hỏi thực đo: `flat` = **\$0,00053**, `agentic` = **\$0,00056**, `wiki` = **\$0,00097**, `graph` = **\$0,00120**, `hybrid` = **\$0,00125**. Vì `wiki` và `graph` đều có chi phí mỗi câu **cao hơn** `flat` (do context dài 2.153–2.795 token so với 1.000 token của `flat`), **chúng không bao giờ hoà vốn bằng tiền token lúc hỏi** (tiết kiệm/câu < 0). Giá trị của `graph` chỉ có thể bù bằng độ chính xác (+2 điểm % so với `flat`, +20 điểm % so với `wiki` với mức giá \$0,1628 một lần index).
4. **Kiểm tra tay 5 câu của judge:**
   - `flat | q07` (judge 0,5): **Đồng ý** — bỏ sót `betweenness`.
   - `agentic | q07` (judge 1,0): **Đồng ý** — nêu đủ `PageRank`, `betweenness`, `eigencentrality` và bổ sung `degree`.
   - `hybrid | q07` (judge 0,5): **Không đồng ý** — câu trả lời nêu đúng và đủ cả `PageRank`, `Betweenness`, `EigenCentrality` lẫn `Closeness`/`Degree`, nhưng judge trừ điểm vì *"adds extra information about Closeness and Degree centrality not mentioned in the reference"*, mâu thuẫn với cách chấm `1,0` của chính judge đó trên `agentic | q07`.
   - `graph | q11` (judge 0,5): **Đồng ý** — khẳng định cần PDFKit thay vì chỉ ra mâu thuẫn với trang `pdf-export`.
   - `wiki | q15` (judge 0,0): **Đồng ý** — generator từ chối trả lời do wiki làm rơi chi tiết `1500`.
   → Tỉ lệ đồng ý: **4/5 (80%)**. Khi judge dùng cùng model `gpt-4.1-mini` với generator, có nguy cơ thiên lệch tự ưu tiên văn phong/cấu trúc của chính mình và không nhất quán với thông tin đúng ngoài `expected` (như `hybrid | q07`).
5. **Ý nghĩa thống kê (Bootstrap 95% CI, 1.000 lần lấy mẫu lại có hoàn lại trên 25 câu, `seed=42`):**
   - `flat - closed_book`: **+62,0 pp**, 95% CI **[+48,0, +76,0] pp** (khác 0 rõ rệt).
   - `graph - wiki`: **+20,0 pp**, 95% CI **[+8,0, +34,0] pp** (khác 0 rõ rệt).
   - `wiki - flat`: **−18,0 pp**, 95% CI **[−34,0, −6,0] pp** (`flat` hơn rõ rệt).
   - `agentic - flat` và `graph - flat`: **+2,0 pp**, 95% CI **[+0,0, +6,0] pp** (chứa 0 → **chưa đủ bằng chứng** kết luận `agentic`/`graph` vượt `flat` trên 25 câu).
   - **Giới hạn:** Cỡ mẫu nhỏ (25 câu), chạy 1 lượt duy nhất, judge cùng model với generator, và giá token trong `.env` là cấu hình người học đặt theo OpenRouter.

## Bonus — Graph trên nhóm khó & Global Summaries (Louvain)

- **Nhóm `multi_hop + cross_component + conflict` (8 câu: `q06, q09, q10, q11, q14, q17, q18, q23`):** `flat`, `agentic`, `graph` và `hybrid` đều đạt **93,8%** (7,5/8 — cùng mất 0,5 ở `q11`), `wiki` đạt **68,8%**, `closed_book` đạt **43,8%**. (Không đạt điều kiện +15 pp so với `flat` vì `flat` với `heading_chunks` và `tokenize()` đã rất mạnh trên corpus 110 trang này.)
- **Global Summaries (`kb/global_rag.py`, Louvain communities):** Phân cụm đồ thị bỏ cạnh cấu trúc và hub cho **45 cộng đồng**, chi phí tóm tắt bằng `MODEL_FAST` là 45 lời gọi (**\$0,0083**). Đánh giá trên 2 câu `aggregation`:
  - `q07`: **1,0** (recall 1,0, 46 lời gọi, \$0,0018) — cộng đồng 21 tóm tắt đầy đủ quan hệ các độ đo centrality, vượt cả `flat` và `hybrid` (0,5).
  - `q21`: **0,0** (recall 0,0, 46 lời gọi, \$0,0016) — thất bại vì tóm tắt cộng đồng chỉ dựa trên triple/tóm tắt ≤ 180 từ nên làm mất danh sách 17 ngôn ngữ cụ thể không được WebGL hỗ trợ trong văn bản gốc. Tổng nhóm `aggregation`: **50%**.

## 8. Khuyến nghị

> *"Với một bộ tài liệu SDK thật của công ty, tôi sẽ chọn **`flat` RAG với `heading_chunks` + tokenizer tách tên API (`camelCase`/`dotted`) làm mặc định, kết hợp `agentic` (hoặc `graph` cục bộ) chỉ khi câu hỏi đa phần hoặc tổng hợp**, vì trên corpus này `flat` đạt **96%** accuracy với độ trễ 2,45s, chỉ 1 lời gọi LLM và chi phí **\$0,0005/câu** (bằng ~40% chi phí mỗi câu của `graph`/`hybrid` và không tốn chi phí index \$0,09–\$0,16). Compiled `wiki` (\$0,0866) hữu ích như lớp kiểm tra chất lượng tài liệu (`_lint.md` phát hiện mâu thuẫn chéo rất tốt) nhưng không nên thay thế chunk gốc lúc hỏi vì việc nén tóm tắt làm mất chi tiết số liệu khiến accuracy giảm còn **78%**. Tương tự, `graph` (98%) chỉ đáng đầu tư khi tài liệu có mật độ ràng buộc chéo/lịch sử API dày đặc cần giải thích bằng đường đi có evidence, vì nếu không cải thiện đáng kể accuracy trên đa số câu đơn thì chi phí index và token ngữ cảnh tăng thêm sẽ không tự hoàn vốn."*
