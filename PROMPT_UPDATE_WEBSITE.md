Update website Loom (repo ini) agar isinya persis sesuai kondisi project
loom-memory terbaru. JANGAN ubah desain/layout/komponen — hanya konten.
Kerjakan dari isi repo ini sendiri: cari semua string versi dan klaim
fitur yang sudah basi, lalu perbarui.

FAKTA TERKINI (sumber kebenaran — jangan mengarang di luar ini):
- Rilis PyPI terbaru: loom-context-graph 0.4.5 (2026-12-17).
- 0.4.1 (2026-12-15): Fase 7 teknis — `loom ask` (onboarding, jawaban
  dari graph dengan sitasi jalur wajib, tanpa LLM; juga tool MCP ke-6
  "ask"), `loom audit` (timeline keputusan per file/symbol), ingest
  non-kode .txt/.eml/.pdf (extra opsional [pdf]=pypdf). Juga doctor
  mendapat cek "name-collision", "package", dan "loom-command".
- 0.4.2 (2026-12-15): `loom ask` polos membuka prompt interaktif
  ("question:") alih-alih error; input kosong keluar dengan contoh
  pemakaian satu baris.
- 0.4.3 (2026-12-15): styling terminal ANSI untuk output CLI manusia
  (ask/context/search/audit/doctor/history). Hanya di TTY; hormati
  NO_COLOR dan TERM=dumb; flag global baru `--no-color`;
  LOOM_FORCE_COLOR=1 untuk memaksa warna (preview). Output --json dan
  yang di-pipe tidak berubah.
- 0.4.4 (2026-12-16): (1) cek update opt-in di `loom doctor` via env
  LOOM_CHECK_UPDATES=1 (bandingkan ke PyPI, timeout pendek, senyap bila
  tidak diaktifkan); (2) anchor `loom ask` lebih bersih (hanya token
  utuh, tidak substring); (3) webhook GitHub sekarang juga meng-ingest
  isi PR/issue (judul, body, review comments) sebagai memory PENDING
  berprovenance capture:github-pr/github-issue (matikan dengan
  LOOM_GITHUB_INGEST=0); (4) paritas GitLab: endpoint
  /api/webhooks/gitlab (header X-Gitlab-Token vs
  LOOM_GITLAB_WEBHOOK_TOKEN), komentar dampak MR (dry-run bila
  LOOM_GITLAB_COMMENT≠1), ingest pending capture:gitlab-mr/gitlab-issue,
  field project gitlab_repo, matikan dengan LOOM_GITLAB_INGEST=0.
- 0.4.5 (2026-12-17): (1) notifikasi hosted best-effort — bila
  LOOM_NOTIFY_WEBHOOK_URL diset (Slack/Discord-compatible), webhook
  ingest yang menyimpan memory pending mengirim ping {"text": ...},
  field respons "notified", kegagalan tidak menggagalkan webhook;
  (2) webhook tiket: POST /api/webhooks/tickets?project=<id> menerima
  payload Jira (termasuk ADF) dan Linear Issue di belakang header
  X-Loom-Ticket-Token (LOOM_TICKET_WEBHOOK_TOKEN), ingest sebagai
  memory pending capture:jira-ticket/capture:linear-ticket — receiver
  saja, polling API tidak dibangun; (3) bundel plugin di repo GitHub:
  plugin Claude Code (claude-plugin/, termasuk marketplace kustom
  .claude-plugin/marketplace.json di root), extension Gemini CLI
  (gemini-extension/), plugin native OpenCode (opencode-plugin/:
  registrasi MCP, command /loom-ask & /loom-setup, injeksi konteks
  sekali per sesi, captureOnIdle opt-in), ekstensi VS Code siap
  publish — semuanya meluncurkan server via
  `uvx --from loom-context-graph loom mcp`; (4) server.json MCP
  Registry disiapkan di root repo (publish menunggu login
  mcp-publisher); (5) aset demo SVG dari output CLI asli
  (docs/demo/loom-demo.svg).
- MCP tools sekarang 6: context, remember, search, forget, history, ask.
- Benchmark tidak berubah: Recall@10 0.929, MRR 0.782.

YANG HARUS DIUBAH DI WEBSITE:
1. Semua klaim versi "0.4.0" pada konten terkini -> 0.4.5 (hero,
   bagian quickstart, footer, badge PyPI). Entri changelog historis
   0.4.0 tetap dibiarkan apa adanya.
2. "5 MCP tools" di mana pun -> 6 tools, tambahkan ask. Perbarui juga
   halaman panduan MCP bila mendaftar tools.
3. Halaman roadmap: Phase 7 jangan lagi "up next / not yet available"
   untuk item teknisnya — onboarding mode, decision audit, dan
   non-code ingest SUDAH shipped di 0.4.1. Yang masih rencana di
   Phase 7 hanya: evaluasi paket tim berbayar dan evaluasi ulang
   marketplace (keduanya digerbang oleh "setelah ada pengguna hosted
   nyata"). Tambahkan Phase 8 (ekosistem): update-check di doctor
   (sudah ada di 0.4.4), ingest GitHub/GitLab/tiket + notifikasi
   hosted (sudah ada di 0.4.5), bundel plugin Claude Code / Gemini
   CLI / OpenCode / VS Code SUDAH ada di repo GitHub dan bisa dipasang
   dari sana (sebutkan sebagai tersedia dari repo, dengan perintah
   install-nya), sedangkan publish ke Marketplace/registry/npm
   masih planned/belum tersedia — JANGAN ditulis seolah listing
   resminya sudah ada.
4. Halaman CLI reference: tambahkan subcommand `ask` (question
   opsional -> prompt interaktif; --limit/--depth/--json) dan `audit`
   (filter --kind decision|constraint|fact), flag global --no-color,
   dan env LOOM_CHECK_UPDATES=1 untuk doctor. Hapus teks yang
   menyatakan ask/audit tidak ada bila ada.
5. Halaman troubleshooting: tambahkan entri baru "loom --version
   gagal / 'the following arguments are required: command'" —
   penyebabnya binary `loom` milik paket PyPI asing bernama `loom`
   yang membayangi (atau instalasi editable lama); perbaikan:
   `pip uninstall loom && pip install --force-reinstall
   loom-context-graph`, verifikasi dengan `where loom` (Windows) /
   `which loom`; sebutkan `loom doctor` kini mendeteksinya sebagai
   cek "name-collision". Perbarui juga entri "loom: command not
   found" bila isinya bertentangan.
6. Halaman changelog: tambahkan entri 0.4.1, 0.4.2, 0.4.3, 0.4.4, 0.4.5
   dengan tanggal dan isi sesuai daftar fakta di atas (cukup bullet
   Added/Fixed per versi).
7. Quickstart: langkah verifikasi boleh menyebut `loom --version`
   -> loom 0.4.5 dan contoh `loom ask "What is connected to
   src/main.py?"` (pertanyaan harus satu argumen, pakai tanda kutip).

YANG JANGAN DIKLAIM:
- Notifikasi hosted (LOOM_NOTIFY_WEBHOOK_URL) dan webhook tiket
  Jira/Linear (LOOM_TICKET_WEBHOOK_TOKEN) SUDAH rilis di 0.4.5 dan
  boleh ditulis sebagai fitur tersedia (hosted mode, opt-in).
- Listing resmi marketplace/registry/npm untuk plugin Claude/
  Gemini/OpenCode/VS Code dan MCP Registry BELUM terbit — bundelnya
  ada di repo GitHub dan bisa dipasang dari sana, tetapi jangan
  tulis "available on the marketplace/registry" sebelum benar-benar
  terdaftar.
- Jangan mengubah angka benchmark, daftar bahasa, atau klaim
  phases 1-6 yang sudah benar.

SELESAI BERSYARAT:
- grep tidak menyisakan "0.4.0" di luar entri changelog historis,
  dan tidak ada teks "5 MCP tools".
- Build situs bersih (npm run build / astro check) tanpa broken link.
- Jangan deploy/push apa pun; serahkan diff untuk saya review.
