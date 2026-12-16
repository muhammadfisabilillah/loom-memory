# Roadmap Pengembangan Loom

## Visi

Loom menjadi **memory layer lokal untuk coding agent**: agent tidak mulai dari nol di setiap sesi, karena konteks kode, catatan, dan keputusan sebelumnya sudah terhubung dalam satu graph — dan setiap konteks yang diberikan bisa dijelaskan alasannya (jalur relasinya), bukan sekadar "teks mirip".

## Positioning

- **Local-first & offline:** satu file store (`.loom/loom.rl`), jalan di mesin user, tanpa kirim kode ke cloud.
- **Graph eksplisit, bukan black-box:** jawaban konteks selalu disertai jarak dan jalur (`via`), lihat `loom/context.py:18`.
- **Bukan** agent memory umum (Mem0/Zep/Letta). Fokus Loom adalah **konteks kode yang terhubung**: file ↔ simbol ↔ note ↔ memory.
- Monetisasi nanti: lokal gratis/open-source → cloud sync & kolaborasi tim berbayar.

## Kondisi sekarang (aset yang sudah ada)

| Aset | Bukti | Status |
| --- | --- | --- |
| Core graph + context query | `loom/context.py`, `loom/schema.py` | ✅ Jalan |
| Ingest Python (AST) + JS/TS (regex) + notes `.md` | `loom/ingest_repo.py:15`, `loom/ingest_notes.py` | ✅ Jalan |
| CLI lengkap (`init/setup/ingest/context/search/remember/ui/install-mcp/mcp`) | `loom/cli.py:149` | ✅ Jalan |
| MCP server 6 tools (`context`, `remember`, `search`, `forget`, `history`, `ask`) + resources/prompts | `loom/mcp_server.py` | ✅ Jalan |
| Web UI + API (sudah deploy) + hosted mode opt-in (`LOOM_REQUIRE_AUTH=1`: auth, multi-project, membership, share link, push/pull, PR webhook) | `app/main.py`, `loom/serverstate.py` | ✅ Jalan (Fase 6) |
| Vector search: embedder pluggable (`hash` default offline, `local`, `api`), lintas Memory/Symbol/Note, reranking confidence×recency; benchmark Recall@10 0.929 | `loom/embed.py`, `loom/retrieve.py` | ✅ Jalan (Fase 3) |
| Auto-memory dari sesi agent | `loom/capture.py` → pending + review queue | ✅ Jalan (Fase 5) |
| Ingest otomatis/incremental | `loom/watch.py` (prune, rename, git hooks, `loom status`) | ✅ Jalan (Fase 2) |
| Bahasa selain Python & JS/TS | tree-sitter Go/Rust/Java/JS/TS + `CALLS`/`INHERITS` (`loom/treeparse.py`) | ✅ Jalan (Fase 4) |
| Onboarding / audit / ingest non-kode | `loom ask`, `loom audit`, ingest `.txt`/`.eml`/`.pdf` | ✅ Jalan (Fase 7 teknis, 0.4.1+) |

## Target pengguna (urut prioritas)

1. Developer solo yang memakai OpenCode/Cursor/Claude Code dan frustrasi agent lupa konteks.
2. Tim kecil yang onboard dev baru ke codebase besar.
3. (Nanti) Perusahaan yang butuh audit keputusan teknis & analisis dampak perubahan.

## Prinsip pengembangan

1. **Distribusi sebelum fitur:** percuma retrieval pintar kalau tidak ada yang bisa install.
2. **Kualitas retrieval diukur, bukan diklaim:** setiap perubahan ranking wajib lolos benchmark evaluasi.
3. **Freshness sebelum kedalaman:** graph basi lebih berbahaya daripada graph dangkal — agent akan percaya konteks yang salah.
4. **Interface stabil:** CLI, API, dan MCP tools adalah kontrak publik; perubahan breaking hanya di major version.
5. **Offline-first tetap:** fitur cloud selalu opsional dan opt-in.

---

## Fase 1 — Bisa dipakai orang lain dalam 5 menit (Minggu 1–3)

**Tujuan:** orang asing bisa `pip install loom-context-graph`, menjalankan `loom setup`, dan dapat nilai dalam < 5 menit tanpa baca source.

- [x] Publish `loom-context-graph` ke PyPI (versi `0.2.0`) — ✅ terpublish 2026-12-13 via trusted publishing (pending publisher cocok, workflow sukses 33 detik)
- [x] CI (GitHub Actions): unit test, graph check, build wheel + verifikasi UI ikut ter-bundle, smoke MCP (`.github/workflows/ci.yml`, `tests/`)
- [x] Quickstart 3 langkah di README; GIF/demo 60 detik: skrip potongan 60 detik ada di `docs/demo-script.md`, rekaman GIF menyusul
- [x] `loom doctor`: cek Python, dependencies, store/graph, registrasi MCP, `loom` command; setiap masalah disertai fix (`loom/doctor.py`)
- [x] Semver + `CHANGELOG.md` mulai dicatat; `loom --version`
- [ ] Tag `v0.2.0` di GitHub — setelah publish (lihat item pertama)
- [x] Bonus dari E2E venv bersih: dukungan file UTF-8 BOM (`utf-8-sig`) di ingest Python/JS/notes + regression test

**Definition of done:** mesin bersih → `pip install loom-context-graph && loom setup` di repo contoh → `loom context <file>` mengembalikan konteks benar, semua tanpa edit manual.

**Metrik:** waktu install→konteks pertama < 5 menit; 0 langkah manual selain 2 perintah.

---

## Fase 2 — Graph selalu segar (Minggu 4–6)

**Tujuan:** graph otomatis mengikuti perubahan kode; user tidak perlu ingat menjalankan `loom ingest`.

- [x] File watcher: ingest inkremental per file berubah (`loom watch`, polling stdlib + debounce, `loom/watch.py`)
- [x] Prune file/symbol terhapus dari graph (+ simbol/import/link basi dibersihkan saat file berubah)
- [x] Git hook opsional (`loom install-hooks`): re-ingest setelah commit/checkout, tidak pernah menggagalkan git
- [x] Deteksi rename file → pindahkan edge `ABOUT`/`MENTIONS` (pairing unik via ukuran + irisan nama simbol), jangan yatimkan memory
- [x] Status freshness di CLI (`loom status`), API (`/api/status`), & UI (badge "updated HH:MM:SS" / "N pending changes"); `last_ingest_at` di Project node, `mtime` (ns) di File node

**Definition of done:** ubah 1 file → dalam < 5 detik graph & memory terkait ter-update; hapus file → node & edge-nya hilang; tidak ada node hantu setelah rename. ✅ Terbukti via 16 unit test (`tests/test_fase2.py`) + E2E watcher proses-terpisah.

**Risiko:**Relate thread-affine (lihat catatan `TODO.md:75`) — watcher harus berbagi satu koneksi/thread dengan benar, jangan buka koneksi per-event.

---

## Fase 3 — Kualitas retrieval (Minggu 7–10)

**Tujuan:** konteks yang benar-benar relevan ada di peringkat atas — terukur dengan angka.

- [x] Interface embedder pluggable di `loom/embed.py`: backend `hash` (default offline, output identik dengan versi lama), `local` (sentence-transformers, extra `[local]`), `api` (OpenAI-compatible, stdlib HTTPS); dimensi index mengikuti backend aktif (`LOOM_EMBED_DIM`)
- [x] Embed simbol & isi note, bukan hanya `Memory` (index `symbol_embedding`/`note_embedding` dibuat saat ingest; pencarian lintas ketiganya via `loom search --all`, MCP, `/api/semantic`)
- [x] Reranking hibrid: Reciprocal Rank Fusion antar list graph/vektor, dengan bobot confidence × recency per memory; semua hasil membawa `score`
- [x] Benchmark evaluasi retrieval: `eval/queries.json` (14 kasus) + `scripts/eval_retrieval.py`, di CI dengan gate Recall@10 ≥ 0.8 — hasil awal **0.929 / MRR 0.782**
- [x] Memory lifecycle: properti `confidence` (0..1, clamp), dedup exact/near-duplicate saat `remember` (`--force` bypass), flag `contradicts_with` untuk memory mirip-tapi-negatif soal target sama, decay recency di ranking dari `created_at`
- [x] Migrasi embedding lama: `loom reembed` idempotent (`--force` untuk ganti backend)

**Definition of done:** Recall@10 benchmark ≥ 80% dan tidak turun > 2 poin dari versi sebelumnya; `loom search "kebalikannya dari X"` menemukan memory yang benar secara makna, bukan hanya kata yang sama.

**Catatan:** embedder hashed saat ini **tidak** menangkap sinonim/parafrase (`loom/embed.py:3`) — benchmark Fase 1 harus dibuat dulu supaya regresi terlihat.

---

## Fase 4 — Kedalaman graph & multi-bahasa (Minggu 11–14)

**Tujuan:** graph cukup kaya untuk menjawab "apa yang terdampak kalau saya ubah ini?".

- [x] Parser tree-sitter: Go, Rust, Java, JS/TS (`loom/treeparse.py`, extra `[treesitter]`; fallback regex tetap menghasilkan simbol+import bila grammar tidak terinstall)
- [x] Relasi baru: `CALLS` (symbol→symbol, resolusi same-file → imported → unik-global, sadar inheritance), `INHERITS`, `TESTS_FOR`, `DEPENDS_ON` (dari `pyproject.toml`/`package.json` → node `Package`)
- [x] Endpoint API & route sebagai node (`Route`: Python decorator AST, JS/Go/Java heuristic scan), file config ditandai `File.is_config`
- [x] Query dampak: `loom context <file> --impact` (+ MCP `impact=true`) → semua yang bergantung transitif via IMPORTS+CALLS terbalik, per depth
- [x] Circular import & file yatim sebagai laporan: `loom report`, `GET /api/report`, panel di UI

**Definition of done:** di repo contoh Go/Rust/TS, import + call graph terisi; `--impact` pada file util tidak melewatkan pemanggil transitif. ✅ Terbukti via `tests/test_fase4.py` (8 test termasuk fallback) + demo repo asli (impact `loom/db.py` = 26 file).

---

## Fase 5 — Agent-native: memory otomatis (Minggu 15–18)

**Tujuan:** user tidak perlu menyuruh agent "ingat ini" — Loom menangkapnya dari sesi kerja.

- [x] Auto-capture: transkrip sesi & pesan commit git → ekstrak keputusan/kendala/alasan berbasis pola → `Memory` `pending` dengan `source` jelas (`capture:transcript`/`capture:git`, `loom/capture.py`); hook sesi agent native per-client menyusul — untuk OpenCode kini tersedia sebagai `captureOnIdle` di `opencode-plugin/` (Fase 8)
- [x] Auto-inject: MCP `resources` (`loom://project/summary`, `loom://pending-review`, `loom://memory/{id}`) + prompt `loom_context` yang mengembang ke pesan konteks trusted (memory confidence < 0.3 tidak pernah di-inject)
- [x] Konfirmasi user (review queue): CLI `loom review`, API `/api/review`, panel UI dengan Accept/Reject — pending tidak terlihat retrieval sampai diterima
- [x] MCP tools: `impact` (Fase 4), `forget`, `history` — append-only, node tetap ada di history
- [x] Ekstensi VS Code: scaffold `vscode-extension/` (panel konteks file aktif + perintah capture/review) — ter-compile TypeScript, belum dipublish ke Marketplace

**Definition of done:** kerjakan tugas 30 menit dengan agent → tutup sesi → buka sesi baru di agent lain → agent menyebut keputusan sesi lama yang relevan tanpa user memberi tahu lagi. ✅ Mekanisme terbukti via `tests/test_fase5.py` (capture → pending tak terlihat → accept → muncul di retrieval, lintas proses MCP terpisah) + smoke CLI capture/review.

**Risiko:** ekstraksi otomatis bisa menyimpan memory salah → mitigasi wajib: provenance (`source`), confidence, dan review queue. Jangan auto-inject memory confidence rendah.

---

## Fase 6 — Web jadi produk tim (Minggu 19–24)

**Tujuan:** web yang sudah deploy berubah dari demo single-user menjadi alat kolaborasi.

- [x] Auth + multi-project + multi-user di FastAPI (`app/main.py` + `loom/serverstate.py`): user PBKDF2 + sesi Bearer, store Relate terpisah per project, membership owner/admin/member, koneksi dimiliki satu worker thread (menghormati batas thread-affine & single-open Relate)
- [x] Amankan `POST /api/remember` dengan auth, membership tulis, validasi, kuota memori per project, dan audit
- [x] Sinkronisasi cloud opt-in: `loom push`/`loom pull` (export/import zip via API), lokal tetap sumber kebenaran, salinan lama disimpan sebagai `.bak` di kedua sisi
- [x] Share link graph (read-only, token ter-hash + expiry) + export/import store
- [x] Analisis dampak PR via webhook GitHub (HMAC-SHA256, dry-run default, posting komentar hanya bila `LOOM_GITHUB_COMMENT=1` — bukan GitHub App/Marketplace)
- [x] Admin: `/api/admin/stats` + `/api/admin/audit` (siapa menulis apa, kapan), kuota project per user & memori per project; audit juga per project

**Definition of done:** dua developer di dua mesin melihat memory & graph yang sama untuk satu project; PR yang menyentuh file berkepentingan tinggi mendapat komentar konteks otomatis. ✅ Terbukti via `tests/test_fase6_state.py`, `tests/test_fase6_api.py` (isolasi antar user/project, share, webhook bertanda tangan), dan `tests/test_fase6_sync.py` (push/pull ke server live sungguhan).

**Keputusan produk di akhir fase ini:** tetap **local-first dengan sync sebagai add-on** — mode lokal tanpa auth adalah default yang persis sama seperti demo, hosted mode hanya aktif lewat `LOOM_REQUIRE_AUTH=1`. Tinjau ulang hanya setelah ada pengguna hosted nyata.

---

## Fase 7 — Vertikal & monetisasi (setelah Fase 6 tervalidasi)

- [x] Onboarding mode: `loom ask "<pertanyaan>"` — jawaban dari graph (bukan LLM), setiap bukti wajib membawa sitasi jalur graph (`seed -[REL]-> target`); pertanyaan tanpa anchor dinyatakan terus terang sebagai VECTOR-only. Juga tool MCP `ask` (`loom/onboarding.py`)
- [x] Audit keputusan: `loom audit [file|symbol] [--kind ...]` — timeline kronologis (terlama dulu) event memory: dibuat, ditandai kontradiksi, direview (`loom/audit.py`)
- [x] Ingest sumber non-kode: `.txt` (transkrip meeting/export tiket), `.eml` (export email, Subject jadi judul note), `.pdf` (extra opsional `[pdf]`/pypdf) di samping `.md` (`loom/ingest_notes.py`)
- [ ] Paket tim berbayar (cloud sync, PR analysis, audit log); lokal tetap gratis — **evaluasi**, hanya setelah ada pengguna hosted nyata (gate keputusan akhir Fase 6)
- [ ] Evaluasi ulang launch marketplace (MCP registry, VS Code Marketplace, Product Hunt) — hanya setelah item di atas tervalidasi

**Polish pasca-0.4.0 (di luar checklist fase, sudah dirilis/dikerjakan):**

- [x] `loom doctor` mendeteksi paket asing bernama `loom` yang membayangi CLI (`name-collision`), metadata basi (`package`), dan `loom` di PATH milik environment lain (`loom-command`) — 0.4.1
- [x] `loom ask` polos membuka prompt interaktif alih-alih dump usage argparse — 0.4.2
- [x] Styling terminal ANSI untuk output CLI manusia (`ask`/`context`/`search`/`audit`/`doctor`/`history`): hanya di TTY, hormati `NO_COLOR`/`--no-color`, `--json`/pipe tidak berubah — belum rilis

---

## Fase 8 — Ekosistem: integrasi & distribusi (setelah gate Fase 7)

**Tujuan:** Loom muncul di tempat developer sudah bekerja, dan sumber konteksnya boleh dari mana saja — asalkan setiap integrasi **terhubung ke graph** (punya edge ke file/symbol) dan **opt-in** (lokal tetap offline-first, kredensial layanan tidak pernah disimpan di mode lokal).

- [x] Visibilitas update: cek `update` opt-in di `loom doctor` (`LOOM_CHECK_UPDATES=1`, PyPI JSON + timeout 3s, peringatan berisi perintah upgrade) + guard di workflow publish bahwa tag == versi `pyproject.toml` == `loom/__init__.py` (versi masih diduplikasi di dua tempat itu; guard yang mencegah drift)
- [x] Siapkan ekstensi VS Code sampai siap publish: command `ask`/`audit`/`setup` baru, README + LICENSE untuk Marketplace, `package.json` lengkap (repo, lisensi, kategori), `npm run compile` bersih, `.vsix` ter-package lokal; `server.json` MCP registry disiapkan di root repo — **publish ke Marketplace + listing MCP registry menunggu akun publisher (`mcp-publisher login`)**
- [x] Bundel plugin Claude Code siap pakai: `.claude-plugin/plugin.json` + `.mcp.json` (server `loom mcp`) + commands (`/loom:ask`, `/loom:setup`) + hook SessionStart (`loom status --json`) di `claude-plugin/` — belum terdaftar di marketplace resmi
- [x] Bundel extension Gemini CLI siap pakai: `gemini-extension.json` (`mcpServers` = `loom mcp`) + `GEMINI.md` context di `gemini-extension/` — bisa dipasang sekarang via `gemini extensions install <github-url>`/path lokal; belum ada listing registry
- [x] Plugin native OpenCode (`opencode-plugin/`, API plugin V2, ter-typecheck terhadap `@opencode/plugin`): registrasi MCP server `loom`, command `/loom-ask` + `/loom-setup`, auto-inject ringkasan graph sekali per sesi via context hook, dan capture transkrip opt-in saat sesi idle (`captureOnIdle`, masuk sebagai memory pending) — belum dipublish ke npm; auto-setup penuh saat sesi pertama masih via command `/loom-setup`
- [x] Varian install sekali-klik di manifest plugin Claude/Gemini: MCP server via `uvx --from loom-context-graph loom mcp` (syarat `uv` + Python 3.11+) — terverifikasi smoke test handshake MCP terhadap paket PyPI (`tests/test_plugin_manifests.py`); varian command `loom` polos tetap didokumentasikan untuk yang sudah terinstall
- [ ] (Belakangan) Arsitektur plugin internal Loom: embedder/sumber ingest/notifier sebagai entry-points yang bisa ditambah pihak ketiga tanpa fork — desain besar, hanya setelah format plugin host di atas stabil
- [x] GitHub diperdalam: ingest isi PR/issue (judul, body, review comments, issue comments via token) sebagai Memory *pending* berprovenance (`capture:github-pr`/`capture:github-issue`, `source_ref` `repo#nomor`) ter-link ke file yang disebut/file berubah; redelivery ter-dedupe; bisa dimatikan `LOOM_GITHUB_INGEST=0` (`loom/github_ingest.py`) — GitHub App tetap dievaluasi terpisah, bukan default
- [x] GitLab parity: `/api/webhooks/gitlab` (MR + issue) untuk komentar dampak **dan** ingest pending (`capture:gitlab-mr`/`capture:gitlab-issue`), field project `gitlab_repo`; token header `X-Gitlab-Token`, fetch/post via `LOOM_GITLAB_TOKEN`
- [x] Tiket masuk sebagai konteks: receiver webhook Jira/Linear (`/api/webhooks/tickets`, token `X-Loom-Ticket-Token`) → Memory pending berprovenance dengan `source_ref` key/identifier tiket, ter-link ke file yang disebut (`loom/ticket_ingest.py`); transkrip Slack/Teams masuk lewat jalur `.txt` yang sudah ada. Polling API Jira/Linear **belum** — webhook adalah jalur hosted resminya
- [x] Notifikasi hosted saja (opt-in): ping best-effort ke `LOOM_NOTIFY_WEBHOOK_URL` (payload `{"text": ...}` ala Slack/Discord) setiap webhook ingest menyimpan memory pending, dengan field `notified` di respons; kegagalan tidak menggagalkan webhook. SMTP/IMAP bawaan sengaja **tidak** — URL diarahkan ke relay sendiri bila ingin email; ingest `.eml` hasil export tetap jalan di mode lokal
- [ ] Hook sesi agent native per-client (sisa Fase 5): capture transkrip otomatis dari OpenCode/Claude tanpa user menyuruh
- [x] Aset demo: `docs/demo/loom-demo.svg` ter-generate dari output CLI asli (`scripts/make_demo_svg.py`, store demo tidak tersentuh) + petunjuk rekam GIF di `docs/demo/README.md` — screencast/video animasi tetap manual opsional

**Definition of done:** developer bisa memasang Loom dari marketplace/registry, melihat notifikasi update tanpa membuka PyPI manual, dan konteks PR+tiket dari GitHub/GitLab muncul di `loom ask` dengan sitasi jalur graph — semua dalam mode hosted/opt-in; mode lokal tidak berubah perilakunya.

---

## Fase 9 — Monetisasi (kondisional, hanya bila gate Fase 7 terpenuhi)

**Tujuan:** mengubah evaluasi Fase 7 menjadi produk, **hanya bila** ada pengguna hosted nyata yang mau membayarnya. Bila gate tidak terpenuhi, fase ini tidak dikerjakan — tidak ada jadwal paksa.

- [ ] Paket tim berbayar: cloud sync, PR analysis, audit log sebagai tier berbayar; Loom lokal tetap gratis dan open-source selamanya
- [ ] Hosted terkelola opsional (self-host tetap didukung penuh, Fase 6)
- [ ] Harga/kuota berbasis data pakai nyata dari mode hosted (bukan asumsi)

**Definition of done:** ada pelanggan tim pertama yang membayar untuk fitur hosted, dan mode lokal gratis tidak dikurangi sedikit pun untuk memaksanya.

---

## Garis waktu (asumsi: 1 developer, kerja fokus)

| Periode | Fase | Milestone yang terlihat keluar |
| --- | --- | --- |
| Mgg 1–3 | Fondasi distribusi | `pip install loom-context-graph` publik, `v0.2.0` |
| Mgg 4–6 | Graph segar | `loom watch`, tidak ada node hantu |
| Mgg 7–10 | Retrieval | Semantic embedding + benchmark CI |
| Mgg 11–14 | Kedalaman | Tree-sitter Go/Rust/Java, `CALLS`, `--impact` |
| Mgg 15–18 | Agent-native | Memory otomatis lintas agent/sesi |
| Mgg 19–24 | Produk tim | Multi-user cloud + PR analysis |
| Setelahnya | Vertikal (Fase 7 teknis) | `loom ask` onboarding, `loom audit`, ingest non-kode — ✅ 0.4.1 |
| Berikutnya | Ekosistem (Fase 8) | Update-check, VS Code/MCP marketplace, plugin Claude/Gemini/OpenCode, GitHub/GitLab/tiket, notifikasi hosted |
| Kondisional | Monetisasi (Fase 9) | Tier tim berbayar — hanya bila ada pengguna hosted nyata |

Kalau pengerjaan paruh waktu, kalikan semua durasi ±2–3×. Urutan fase jangan dibalik: distribusi → freshness → kualitas → kedalaman → otomatisasi → tim → vertikal → ekosistem.

## Sengaja TIDAK dikerjakan dulu

- Chat LLM di dalam web UI — Loom adalah penyedia konteks, bukan agent itu sendiri.
- Editor kode sendiri / fork VS Code.
- Memory umum non-kode (preferensi harian, dokumen pribadi) — di luar positioning.
- Refactor besar skema graph sebelum Fase 4 selesai; tambah relasi secara aditif saja.

## Risiko utama

| Risiko | Mitigasi |
| --- | --- |
| Memory basi/salah dipercaya agent | Provenance + confidence + review queue (Fase 3 & 5), decay |
| Kompetitor memory agent umum lebih cepat | Fokus graph kode eksplisit + local-first/offline |
| Relate/thread-affine membatasi skalabilitas web (`TODO.md:75`) | Satu koneksi per proses; evaluasi ulang hanya bila Fase 6 benar-benar butuh multi-proses |
| Scope melebar jadi "semua knowledge graph" | Positioning di atas; daftar "tidak dikerjakan" sebagai pagar |

## Cara memakai roadmap ini

- Pilih satu fase aktif; fase berikutnya mulai hanya bila *definition of done* fase aktif tercapai.
- Setiap fase dibuka dengan isu GitHub berisi checklist fase itu, ditutup dengan tag versi + catatan rilis.
- Tinjau tiap 2 minggu: metrik fase, pengguna nyata (bukan asumsi), dan apakah urutan masih masuk akal.
