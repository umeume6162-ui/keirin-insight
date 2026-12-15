# RI3 source register — 2026-12-16

RI3 is a new system; legacy collection and GAS are not prerequisites. Only approved new data sources and independent RI3 ledgers are in scope. No historical backfill or prediction research during initial acceptance.

| Source | Role | Observed status | Collection / publication |
|---|---|---|---|
| K-Dreams | Candidate result and entry source | Run 49554831893: robots.txt HTTP 200 text/html, 33701 bytes; policy unverifiable | HOLD; no race request or publish |
| KEIRIN.JP | Official alternative candidate | Run 49555616084: public search path disallowed by robots | HOLD; no race request or publish |
| Tospo | Independent roster candidate | Runs 49579892127 and 49581201036: listing reachable, Toyohashi 4R seven-car roster shape verified | One-off technical verification only; recurring acquisition/storage/redistribution unconfirmed |
| netkeirin | Result candidate | Run 49581986639: all seven car/name/prefecture/period identities matched Tospo and seven unique finish ranks | One-off technical verification only; official confirmation and storage/redistribution decision pending |

Official references: https://www.keirin.jp/pc/dfw/portal/guest/policy/index.html ; https://www.keirin.jp/pc/search ; https://www.keirin.jp/pc/top ; https://keirin.kdreams.jp/info/sitepolicy/ . KEIRIN.JP policy recognizes statutory exceptions including private reproduction and quotation, and prohibits unauthorized use beyond private use for monetary consideration. It does not establish an unrestricted automated data-feed license. Do not infer permissions from HTTP 200 or robots alone; no undocumented endpoint dependency or access circumvention. Keep raw data private; publication requires a separate decision. Confirm supported public result/entry access, data provision, permitted frequency, personal noncommercial storage, public aggregation and factual result redistribution with JKA. No paid service without owner approval.

Acceptance stages: source policy and applicable terms → documented supported access → complete fresh race and identity check → atomic RI3 write → readback → scheduled run and coverage verification → separate publication review. Policy-only job completion is not acquisition success.

## Current evidence and remaining gate (2026-12-16 JST)

- 00:54:36: Toyohashi 2026-12-11 4R, two-media crosscheck 7/7; official_confirmation=false, writes=0. https://github.com/umeume6162-ui/keirin-insight/actions/runs/49581986639
- Independent Sheets read: RI3_KEIRIN_RESULTS, sheetId 73150002, A1:I1000 returns header only. No real results stored. The audit job is read-only and requires exact tab identity.
- netkeirin terms, Article 14, restrict use beyond private use even for noncopyrightable data: https://keirin.netkeiba.com/info/kiyaku/ . Article 15 restricts commercial use. Tospo policy: https://keirin.tokyo-sports.co.jp/list/info/privacypolicy . Private use and permitted factual processing must be assessed separately from public disclosure. No confirmed authorization for recurring extraction and public race rows. No assumption that a public URL or robots allowance grants redistribution rights.
- Provider inquiry: request permitted machine-readable source, noncommercial private Sheets storage, daily request limits, separate aggregate publication and factual race-row publication conditions. netkeirin help/contact: https://keirin.netkeiba.com/regist/help.html . No inquiry sent; no paid agreement.
- Do not repeat the same schema probe as progress. Next acceptance requires an eligible source, documented usage decision and approved official verification path, then fresh acquisition, atomic write, reread and actual scheduled run. Keep public site limited to operational evidence until publication scope is established.
