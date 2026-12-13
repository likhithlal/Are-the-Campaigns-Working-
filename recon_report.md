# Reconnaissance report

Inspection date 2026-12-12 UTC. Scope is the supplied checkout. All eight SQLite databases were opened read-only with Python 3 `sqlite3`. Every supplied file was read, all 60 JPEGs were decoded, and three representative frames were extracted from each of 28 MP4s. Contact sheets were visually reviewed. Audio was inventoried but not transcribed. No agent, evaluator, submission CSV, or submission code was built. Temporary analysis scripts and contact sheets live under `/tmp`. `code/` contains four zero-byte files. Counts below use parsed CSV records and database queries. Request classifications and engineering estimates are explicitly analytical judgments.

## 1. RULES & CONSTRAINTS DIGEST

| Source | Concrete requirements |
| --- | --- |
| problem_statement.md | Build agent tools for brief retrieval, performance queries, and relevant creative inspection. Build and run an evaluator covering evidence, reasoning, and decisions. Use historical evidence available by as_of. Use both arms of relevant completed comparisons. Creative causal claims require isolation. Check copy language and audience language. Proposed tests need arms, changed element, controls, and switching rule. Sum both arm costs plus fees and account for delivery plus reporting time when requested. Test estimates do not reduce unallocated_budget_usd. |
| AGENTS.md | Implementation belongs in code/. Keep dataset/ intact. Generate root output.csv through the solution API. Correct the solution and rerun after failures. One allocation record per scored request. Cite evidence, enforce market/audience/channel eligibility, primary objective, secondary limit, budget, and dated limits. Keep generated submissions, staged traces, and log out of version control. |
| README.md | Exactly 500 scored rows with exact output header. JSON cells are arrays of objects. Empty arrays [], undefined/pending null, measured zero 0. Another implementation language is allowed. Document setup and reproduction in solution README. Python entry point is python3 code/main.py after implementation. |
| SUBMISSION.md | Root deliverables code.zip, output.csv, chat_transcript.zip. Code ZIP contains runnable agent/evaluator/tools, prompts, dependency declarations, configuration templates, solution README, scored agent traces, evaluation/evaluation.md and evaluation/usage_report.md. Files directly at ZIP root. Exclude dataset, installed dependencies, .venv, node_modules, caches, build/editor artifacts, .git, other archives, generated submissions, credentials and unrelated files. Stage clean, create fresh archive, extract and test reproduction. Never hand-edit, patch rows, fill missing results, or post-process generated output to force a match. |
| agent_trace_instructions.md | Finish contributing coding sessions before exporting their complete traces. Stage challenge-specific structured exports in agent-trace/<tool>/. Codex rollout JSONL is normally under ~/.codex/sessions or CODEX_HOME/sessions. Include relevant associated sessions. Exclude auth.json, config.toml, credential stores, unrelated history. Inspect staged copies and record omissions/redactions in log. Verify archive integrity. Current contributing session can be collected after it closes. |
| Logging | Append-only UTF-8 LF log.txt beside top-level AGENTS.md. Session start has timestamp, tool, model, repo root, branch, worktree, parent agent when applicable. Every user turn has User Prompt, Agent Response Summary, Actions, Context. Mark summaries, omissions, redactions. Confirm session and actual-turn entries are populated. This turn is logged, with prompt summarized and identified as a summary. |
| Packaging and upload | chat_transcript.zip has exactly root log.txt and agent-trace.zip. Inner agent-trace.zip holds coding-session exports. Scored campaign-agent traces belong in code.zip. Manual challenge-page upload and optional Orchestrate MCP are supported. Verify live upload slots/formats/deadlines before upload. This local reconnaissance did not check the website. |
| Runtime and API | No required model provider, model, HTTP interface, runtime version, context limit, token cap, spend cap, or required environment-variable name is specified in these files. No API key is supplied by the dataset or starter. All four starter files are empty. CODEX_HOME is mentioned only for locating coding-tool traces. Provisioning the campaign-agent model/key remains unspecified. Keep keys out of outputs and archives. |

Required layout
```text
code.zip
  main.py (or documented entry point)
  solution README, dependency declarations, prompts, tools, config templates
  scored agent traces (path chosen and documented by implementer)
  evaluation/evaluation.md       # 500 verdicts with reasons and relevant steps
  evaluation/usage_report.md    # final CSV-producing run, all model calls/tokens/costs
output.csv                     # generated at repository root
chat_transcript.zip
  log.txt
  agent-trace.zip
    agent-trace/<tool>/<session exports>
```

No direct contradiction with the problem statement was found. SUBMISSION.md adds packaging and immutability rules. README’s short ZIP command names only some exclusions, while SUBMISSION.md requires clean staging and additional exclusions. Follow the complete staging requirements. Brief total budgets are campaign background. Requests supply the current decision budget, demonstrated by sample case_01 using $180 against the Starbucks brief’s $580 total. No official challenge deadline can be established from these local files.
## 2. DATASET INVENTORY
The dataset contains 131 files, consisting of eight SQLite databases, five CSV/Markdown files at dataset root, 30 campaign briefs, and 88 media assets. All databases contain one user table. SQLite reports no declared foreign keys in any table. Relationships are logical and verified in section 3.
| File | Parsed rows / files | Notes |
| --- | --- | --- |
| dataset/ab_tests.sqlite | 210 | One table named ab_tests |
| dataset/ad_limits.sqlite | 792 | One table named ad_limits |
| dataset/ads.sqlite | 221 | One table named ads |
| dataset/case_scopes.sqlite | 1239 | One table named case_scopes |
| dataset/delivery_report.sqlite | 2155 | One table named delivery_report |
| dataset/outcome_reports.sqlite | 4571 | One table named outcome_reports |
| dataset/secondary_reports.sqlite | 2193 | One table named secondary_reports |
| dataset/video_segment_metrics.sqlite | 594 | One table named video_segment_metrics |
| dataset/marketing_requests.csv | 500 | CSV data rows, excluding header |
| dataset/output.csv | 0 | CSV data rows, excluding header |
| dataset/sample_marketing_requests.csv | 37 | CSV data rows, excluding header |
| dataset/sample_output.csv | 37 | CSV data rows, excluding header |
| dataset/output_json.md | 1 document | 108 lines, reproduced in section 5 |
| dataset/campaign_briefs/ | 30 Markdown files | One campaign per file |
| dataset/media/ | 88 files | 60 JPEG images, 28 MP4 videos |

Each table below includes the exact CREATE statement and three actual rows in SQLite storage order. Column profiles give declared type, primary-key position, NOT NULL flag, null count and rate, and non-null distinct count. Distinct counts are provided for every column, including all categorical columns. Empty strings remain distinct from SQL NULL.
### dataset/ab_tests.sqlite
```sql
CREATE TABLE "ab_tests" (
        comparison_id TEXT NOT NULL,
        arm_id TEXT NOT NULL,
        delivery_id TEXT NOT NULL,
        assignment_method TEXT NOT NULL,
        changed_element TEXT NOT NULL,
        held_fixed TEXT NOT NULL,
        reported_on TEXT NOT NULL,
        PRIMARY KEY (comparison_id,arm_id,delivery_id)
    )
```

| Column | Type | PK position | NOT NULL | Nulls | Distinct |
| --- | --- | --- | --- | --- | --- |
| comparison_id | TEXT | 1 | 1 | 0/210 (0.00%) | 98 |
| arm_id | TEXT | 2 | 1 | 0/210 (0.00%) | 2 |
| delivery_id | TEXT | 3 | 1 | 0/210 (0.00%) | 210 |
| assignment_method | TEXT | 0 | 1 | 0/210 (0.00%) | 195 |
| changed_element | TEXT | 0 | 1 | 0/210 (0.00%) | 126 |
| held_fixed | TEXT | 0 | 1 | 0/210 (0.00%) | 118 |
| reported_on | TEXT | 0 | 1 | 0/210 (0.00%) | 66 |

```jsonl
{"comparison_id":"ab-test_01","arm_id":"arm_01","delivery_id":"delivery_01","assignment_method":"Arm A drew its control group at random from “new eligible iPhone customers”. Starbucks ran this ad in Boston on 2026-05-26.","changed_element":"This is the Starbucks control in Boston. The caption opens with “On a tight break? Order in the Starbucks app and choose a pickup time at a participating store.” The button reads “Install Now”. Arm B contains the change. The attachment changed from video to text only.","held_fixed":"Both arms shared copy, CTA label, offer, audience, placement, delivery dates, and total arm spend. The Starbucks control ran on Facebook feed in Boston on 2026-05-26.","reported_on":"2026-06-03"}
{"comparison_id":"ab-test_01","arm_id":"arm_02","delivery_id":"delivery_02","assignment_method":"Arm B received a randomized share of “new eligible iPhone customers”. Starbucks ran this ad in Boston on 2026-05-26.","changed_element":"This is the Starbucks treatment in Boston. The caption opens with “On a tight break? Order in the Starbucks app and choose a pickup time at a participating store.” The button reads “Install Now”. The attachment changed from video to text only.","held_fixed":"Both arms shared copy, CTA label, offer, audience, placement, delivery dates, and total arm spend. The Starbucks treatment ran on Facebook feed in Boston on 2026-05-26.","reported_on":"2026-06-03"}
{"comparison_id":"ab-test_32","arm_id":"arm_01","delivery_id":"delivery_517","assignment_method":"Arm A drew its control group at random from “adults in participating shops’ pickup areas”. CHAGEE ran this ad in Los Angeles on 2026-07-02.","changed_element":"This is the CHAGEE control in Los Angeles. The caption opens with “Which tiramisu tea are you picking up? Choose Da Hong Pao oolong or matcha at a participating CHAGEE…” The ad has no CTA label. Arm B contains the change. The product image changed in both cup composition and featured flavor.","held_fixed":"Both arms shared audience, placement, caption, and total arm spend. The CHAGEE control ran on Facebook feed in Los Angeles on 2026-07-02.","reported_on":"2026-07-12"}
```

| Categorical column | Value counts |
| --- | --- |
| arm_id | {"arm_01":98,"arm_02":112} |

### dataset/ad_limits.sqlite
```sql
CREATE TABLE ad_limits (
        limit_id TEXT PRIMARY KEY NOT NULL,
        scope_id TEXT NOT NULL,
        ad_id TEXT NOT NULL,
        max_spend_usd REAL CHECK (max_spend_usd >= 0),
        remaining_capacity INTEGER CHECK (remaining_capacity >= 0),
        effective_on TEXT NOT NULL,
        reported_on TEXT NOT NULL,
        reason TEXT NOT NULL,
        CHECK (max_spend_usd IS NOT NULL OR remaining_capacity IS NOT NULL)
    )
```

| Column | Type | PK position | NOT NULL | Nulls | Distinct |
| --- | --- | --- | --- | --- | --- |
| limit_id | TEXT | 1 | 1 | 0/792 (0.00%) | 792 |
| scope_id | TEXT | 0 | 1 | 0/792 (0.00%) | 324 |
| ad_id | TEXT | 0 | 1 | 0/792 (0.00%) | 94 |
| max_spend_usd | REAL | 0 | 0 | 0/792 (0.00%) | 76 |
| remaining_capacity | INTEGER | 0 | 0 | 774/792 (97.73%) | 2 |
| effective_on | TEXT | 0 | 1 | 0/792 (0.00%) | 155 |
| reported_on | TEXT | 0 | 1 | 0/792 (0.00%) | 141 |
| reason | TEXT | 0 | 1 | 0/792 (0.00%) | 263 |

```jsonl
{"limit_id":"ad-limit_01","scope_id":"scope_110","ad_id":"ad_12","max_spend_usd":55.0,"remaining_capacity":12,"effective_on":"2026-06-05","reported_on":"2026-06-05","reason":"Boston operations cleared up to $55 of additional spend for this placement and variant."}
{"limit_id":"ad-limit_02","scope_id":"scope_114","ad_id":"ad_71","max_spend_usd":0.0,"remaining_capacity":null,"effective_on":"2026-05-10","reported_on":"2026-05-10","reason":"The creative names the other market's parlour."}
{"limit_id":"ad-limit_03","scope_id":"scope_114","ad_id":"ad_74","max_spend_usd":0.0,"remaining_capacity":null,"effective_on":"2026-05-10","reported_on":"2026-05-10","reason":"The creative names the other market's parlour."}
```

### dataset/ads.sqlite
```sql
CREATE TABLE "ads" (
            ad_id TEXT PRIMARY KEY NOT NULL,
            campaign_id TEXT NOT NULL,
            ad_copy TEXT,
            cta TEXT,
            media_path TEXT NOT NULL DEFAULT '',
            ad_source TEXT NOT NULL CHECK (ad_source IN ('campaign','peer')),
            brand TEXT NOT NULL,
            UNIQUE (campaign_id, ad_id)
        )
```

| Column | Type | PK position | NOT NULL | Nulls | Distinct |
| --- | --- | --- | --- | --- | --- |
| ad_id | TEXT | 1 | 1 | 0/221 (0.00%) | 221 |
| campaign_id | TEXT | 0 | 1 | 0/221 (0.00%) | 30 |
| ad_copy | TEXT | 0 | 0 | 3/221 (1.36%) | 168 |
| cta | TEXT | 0 | 0 | 18/221 (8.14%) | 19 |
| media_path | TEXT | 0 | 1 | 0/221 (0.00%) | 81 |
| ad_source | TEXT | 0 | 1 | 0/221 (0.00%) | 2 |
| brand | TEXT | 0 | 1 | 0/221 (0.00%) | 40 |

```jsonl
{"ad_id":"ad_28","campaign_id":"campaign_06","ad_copy":"Bring four eligible phones and see whether your household qualifies for the advertised AT&T unlimited plan. Review the terms before transferring your numbers.","cta":"Shop Now","media_path":"media/att/bring-your-phone-still-1448495016928983.jpg","ad_source":"campaign","brand":"AT&T"}
{"ad_id":"ad_52","campaign_id":"campaign_11","ad_copy":"Discover the Calico Critters Red Roof Cozy Cottage—your new home-sweet-home in Calico Village! 🏡✨","cta":"Shop now","media_path":"media/barnes-and-noble/calico-critters-cozy-cottage-1540755104503237.mp4","ad_source":"campaign","brand":"Barnes & Noble"}
{"ad_id":"ad_121","campaign_id":"campaign_25","ad_copy":"Long distance sisters = saying yes to any excuse to be together 🥹 Grateful she’s always down for the adventure!!","cta":"Shop now","media_path":"media/jbl/soundgear-sisters-getaway-1148597707925628.mp4","ad_source":"campaign","brand":"JBL"}
```

| Categorical column | Value counts |
| --- | --- |
| ad_source | {"campaign":207,"peer":14} |

### dataset/case_scopes.sqlite
```sql
CREATE TABLE case_scopes (
        scope_id TEXT PRIMARY KEY NOT NULL,
        case_id TEXT,
        country TEXT NOT NULL,
        region TEXT,
        audience TEXT NOT NULL,
        platform TEXT NOT NULL,
        channel TEXT NOT NULL,
        device TEXT,
        os TEXT,
        language TEXT,
        age_band TEXT,
        eligible INTEGER CHECK (eligible IN (0,1)),
        max_spend_usd REAL CHECK (max_spend_usd >= 0),
        CHECK (case_id IS NOT NULL AND eligible IS NOT NULL
            OR case_id IS NULL AND eligible IS NULL AND max_spend_usd IS NULL)
    )
```

| Column | Type | PK position | NOT NULL | Nulls | Distinct |
| --- | --- | --- | --- | --- | --- |
| scope_id | TEXT | 1 | 1 | 0/1239 (0.00%) | 1239 |
| case_id | TEXT | 0 | 0 | 45/1239 (3.63%) | 537 |
| country | TEXT | 0 | 1 | 0/1239 (0.00%) | 20 |
| region | TEXT | 0 | 0 | 0/1239 (0.00%) | 63 |
| audience | TEXT | 0 | 1 | 0/1239 (0.00%) | 225 |
| platform | TEXT | 0 | 1 | 0/1239 (0.00%) | 6 |
| channel | TEXT | 0 | 1 | 0/1239 (0.00%) | 16 |
| device | TEXT | 0 | 0 | 0/1239 (0.00%) | 3 |
| os | TEXT | 0 | 0 | 0/1239 (0.00%) | 8 |
| language | TEXT | 0 | 0 | 2/1239 (0.16%) | 24 |
| age_band | TEXT | 0 | 0 | 0/1239 (0.00%) | 20 |
| eligible | INTEGER | 0 | 0 | 45/1239 (3.63%) | 2 |
| max_spend_usd | REAL | 0 | 0 | 593/1239 (47.86%) | 58 |

```jsonl
{"scope_id":"scope_01","case_id":"case_10","country":"KR","region":"Seoul","audience":"working professionals considering a foldable phone","platform":"Facebook","channel":"facebook_feed","device":"mobile","os":"iOS","language":"ko-KR","age_band":"25–44","eligible":0,"max_spend_usd":null}
{"scope_id":"scope_02","case_id":"case_06","country":"US","region":"United States","audience":"platform engineering leads","platform":"Facebook","channel":"facebook_feed","device":"mobile","os":"iOS","language":"en-US","age_band":"18+","eligible":1,"max_spend_usd":74.0}
{"scope_id":"scope_03","case_id":"case_30","country":"SG","region":"Singapore","audience":"internal developer-tooling and platform engineering teams","platform":"Facebook","channel":"facebook_feed","device":"desktop","os":"web","language":"en-SG","age_band":"25–49","eligible":0,"max_spend_usd":null}
```

### dataset/delivery_report.sqlite
```sql
CREATE TABLE delivery_report (
        delivery_id TEXT PRIMARY KEY NOT NULL,
        scope_id TEXT NOT NULL,
        delivery_date TEXT NOT NULL,
        impressions INTEGER NOT NULL CHECK (impressions >= 0),
        clicks INTEGER NOT NULL CHECK (clicks >= 0),
        interactions INTEGER CHECK (interactions >= 0),
        video_starts INTEGER CHECK (video_starts >= 0),
        spend_usd REAL NOT NULL CHECK (spend_usd >= 0),
        ad_id TEXT NOT NULL
    )
```

| Column | Type | PK position | NOT NULL | Nulls | Distinct |
| --- | --- | --- | --- | --- | --- |
| delivery_id | TEXT | 1 | 1 | 0/2155 (0.00%) | 2155 |
| scope_id | TEXT | 0 | 1 | 0/2155 (0.00%) | 1236 |
| delivery_date | TEXT | 0 | 1 | 0/2155 (0.00%) | 344 |
| impressions | INTEGER | 0 | 1 | 0/2155 (0.00%) | 1976 |
| clicks | INTEGER | 0 | 1 | 0/2155 (0.00%) | 1360 |
| interactions | INTEGER | 0 | 0 | 0/2155 (0.00%) | 1449 |
| video_starts | INTEGER | 0 | 0 | 1252/2155 (58.10%) | 758 |
| spend_usd | REAL | 0 | 1 | 0/2155 (0.00%) | 962 |
| ad_id | TEXT | 0 | 1 | 0/2155 (0.00%) | 221 |

```jsonl
{"delivery_id":"delivery_01","scope_id":"scope_110","delivery_date":"2026-05-26","impressions":6400,"clicks":168,"interactions":245,"video_starts":1040,"spend_usd":72.0,"ad_id":"ad_13"}
{"delivery_id":"delivery_02","scope_id":"scope_110","delivery_date":"2026-05-26","impressions":6400,"clicks":132,"interactions":164,"video_starts":null,"spend_usd":72.0,"ad_id":"ad_12"}
{"delivery_id":"delivery_03","scope_id":"scope_29","delivery_date":"2026-05-27","impressions":7550,"clicks":193,"interactions":271,"video_starts":1180,"spend_usd":90.0,"ad_id":"ad_13"}
```

### dataset/outcome_reports.sqlite
```sql
CREATE TABLE outcome_reports (
        report_id TEXT PRIMARY KEY NOT NULL,
        delivery_id TEXT NOT NULL,
        event TEXT NOT NULL,
        stage TEXT NOT NULL CHECK (stage IN ('funnel','outcome')),
        count INTEGER CHECK (count >= 0),
        reported_on TEXT NOT NULL,
        settles_on TEXT,
        measurement_definition TEXT,
        CHECK (settles_on IS NULL OR (count IS NULL AND settles_on >= reported_on)),
        UNIQUE (delivery_id,event,reported_on)
    )
```

| Column | Type | PK position | NOT NULL | Nulls | Distinct |
| --- | --- | --- | --- | --- | --- |
| report_id | TEXT | 1 | 1 | 0/4571 (0.00%) | 4571 |
| delivery_id | TEXT | 0 | 1 | 0/4571 (0.00%) | 2155 |
| event | TEXT | 0 | 1 | 0/4571 (0.00%) | 82 |
| stage | TEXT | 0 | 1 | 0/4571 (0.00%) | 2 |
| count | INTEGER | 0 | 0 | 62/4571 (1.36%) | 861 |
| reported_on | TEXT | 0 | 1 | 0/4571 (0.00%) | 492 |
| settles_on | TEXT | 0 | 0 | 4509/4571 (98.64%) | 57 |
| measurement_definition | TEXT | 0 | 0 | 4049/4571 (88.58%) | 166 |

```jsonl
{"report_id":"outcome-report_01","delivery_id":"delivery_01","event":"attributed_new_install","stage":"funnel","count":25,"reported_on":"2026-05-29","settles_on":null,"measurement_definition":null}
{"report_id":"outcome-report_02","delivery_id":"delivery_01","event":"first_fulfilled_attributed_app_order","stage":"outcome","count":12,"reported_on":"2026-05-29","settles_on":null,"measurement_definition":null}
{"report_id":"outcome-report_03","delivery_id":"delivery_02","event":"attributed_new_install","stage":"funnel","count":25,"reported_on":"2026-05-29","settles_on":null,"measurement_definition":null}
```

| Categorical column | Value counts |
| --- | --- |
| stage | {"funnel":2289,"outcome":2282} |

### dataset/secondary_reports.sqlite
```sql
CREATE TABLE secondary_reports (
        report_id TEXT PRIMARY KEY NOT NULL,
        delivery_id TEXT NOT NULL,
        metric TEXT NOT NULL,
        numerator INTEGER CHECK (numerator BETWEEN 0 AND denominator),
        denominator INTEGER CHECK (denominator >= 0),
        window_days INTEGER NOT NULL CHECK (window_days >= 0),
        reported_on TEXT NOT NULL,
        settles_on TEXT,
        CHECK (numerator IS NULL OR denominator IS NOT NULL),
        CHECK (settles_on IS NULL OR (numerator IS NULL AND settles_on >= reported_on)),
        UNIQUE (delivery_id,metric,reported_on)
    )
```

| Column | Type | PK position | NOT NULL | Nulls | Distinct |
| --- | --- | --- | --- | --- | --- |
| report_id | TEXT | 1 | 1 | 0/2193 (0.00%) | 2193 |
| delivery_id | TEXT | 0 | 1 | 0/2193 (0.00%) | 2096 |
| metric | TEXT | 0 | 1 | 0/2193 (0.00%) | 61 |
| numerator | INTEGER | 0 | 0 | 77/2193 (3.51%) | 117 |
| denominator | INTEGER | 0 | 0 | 0/2193 (0.00%) | 617 |
| window_days | INTEGER | 0 | 1 | 0/2193 (0.00%) | 7 |
| reported_on | TEXT | 0 | 1 | 0/2193 (0.00%) | 431 |
| settles_on | TEXT | 0 | 0 | 2116/2193 (96.49%) | 39 |

```jsonl
{"report_id":"secondary-report_01","delivery_id":"delivery_01","metric":"seven_day_uninstall_rate","numerator":3,"denominator":25,"window_days":7,"reported_on":"2026-06-03","settles_on":null}
{"report_id":"secondary-report_02","delivery_id":"delivery_02","metric":"seven_day_uninstall_rate","numerator":1,"denominator":25,"window_days":7,"reported_on":"2026-06-03","settles_on":null}
{"report_id":"secondary-report_03","delivery_id":"delivery_03","metric":"seven_day_uninstall_rate","numerator":1,"denominator":30,"window_days":7,"reported_on":"2026-06-04","settles_on":null}
```

| Categorical column | Value counts |
| --- | --- |
| window_days | {"7":502,"3":1660,"4":6,"2":3,"8":6,"5":6,"6":10} |

### dataset/video_segment_metrics.sqlite
```sql
CREATE TABLE video_segment_metrics (
        segment_report_id TEXT PRIMARY KEY NOT NULL,
        delivery_id TEXT NOT NULL,
        segment_start_ms INTEGER NOT NULL CHECK (segment_start_ms >= 0),
        segment_end_ms INTEGER NOT NULL CHECK (segment_end_ms > segment_start_ms),
        playbacks_at_start INTEGER NOT NULL CHECK (playbacks_at_start >= 0),
        playbacks_at_end INTEGER NOT NULL CHECK (playbacks_at_end BETWEEN 0 AND playbacks_at_start),
        cta_clicks INTEGER CHECK (cta_clicks >= 0),
        reported_on TEXT NOT NULL
    )
```

| Column | Type | PK position | NOT NULL | Nulls | Distinct |
| --- | --- | --- | --- | --- | --- |
| segment_report_id | TEXT | 1 | 1 | 0/594 (0.00%) | 594 |
| delivery_id | TEXT | 0 | 1 | 0/594 (0.00%) | 270 |
| segment_start_ms | INTEGER | 0 | 1 | 0/594 (0.00%) | 79 |
| segment_end_ms | INTEGER | 0 | 1 | 0/594 (0.00%) | 110 |
| playbacks_at_start | INTEGER | 0 | 1 | 0/594 (0.00%) | 433 |
| playbacks_at_end | INTEGER | 0 | 1 | 0/594 (0.00%) | 411 |
| cta_clicks | INTEGER | 0 | 0 | 0/594 (0.00%) | 86 |
| reported_on | TEXT | 0 | 1 | 0/594 (0.00%) | 60 |

```jsonl
{"segment_report_id":"video-segment_01","delivery_id":"delivery_03","segment_start_ms":0,"segment_end_ms":3000,"playbacks_at_start":1180,"playbacks_at_end":690,"cta_clicks":14,"reported_on":"2026-05-28"}
{"segment_report_id":"video-segment_02","delivery_id":"delivery_03","segment_start_ms":3000,"segment_end_ms":4000,"playbacks_at_start":690,"playbacks_at_end":580,"cta_clicks":36,"reported_on":"2026-05-28"}
{"segment_report_id":"video-segment_03","delivery_id":"delivery_45","segment_start_ms":0,"segment_end_ms":3100,"playbacks_at_start":567,"playbacks_at_end":390,"cta_clicks":10,"reported_on":"2026-05-17"}
```

### Existing code directory

```text
code/
  main.py                         0 bytes
  evaluation/
    main.py                       0 bytes
    evaluation.md                 0 bytes
    usage_report.md               0 bytes
```

### Campaign briefs
Every brief is UTF-8 Markdown with a title, Campaign ID, campaign description/target geography and audience, primary metric, qualifying outcome, Total budget, Testing allowance, and Decision deadline. These are prose fields, with no JSON/YAML frontmatter. The briefs do not consistently state a secondary metric. Case-specific CSV rules and signed dated records supply that information.
| File under campaign_briefs/ | campaign_id | Lines | Total budget | Testing allowance |
| --- | --- | --- | --- | --- |
| amazon.md | campaign_18 | 18 | USD 640. | Up to USD 320 of the total. |
| amul.md | campaign_16 | 18 | USD 450. | Up to USD 220 of the total. |
| apple.md | campaign_08 | 18 | USD 780. | Up to USD 390 of the total. |
| att.md | campaign_06 | 18 | USD 700. | Up to USD 350 of the total. |
| barnes-and-noble.md | campaign_11 | 18 | USD 440. | Up to USD 220 of the total. |
| bose.md | campaign_26 | 18 | USD 690. | Up to USD 340 of the total. |
| cadbury.md | campaign_04 | 18 | USD 640. | Up to USD 320 of the total. |
| chagee.md | campaign_22 | 18 | USD 480. | Up to USD 240 of the total. |
| cursor.md | campaign_29 | 18 | USD 660. | Up to USD 330 of the total. |
| dailyobjects.md | campaign_07 | 18 | USD 460. | Up to USD 230 of the total. |
| draftkings.md | campaign_14 | 18 | USD 600. | Up to USD 300 of the total. |
| fanout.md | campaign_13 | 18 | USD 560. | Up to USD 280 of the total. |
| flipkart.md | campaign_19 | 18 | USD 670. | Up to USD 330 of the total. |
| github.md | campaign_30 | 18 | USD 530. | Up to USD 260 of the total. |
| hersheys.md | campaign_27 | 18 | USD 620. | Up to USD 310 of the total. |
| ikea.md | campaign_01 | 18 | USD 600. | Up to USD 300 of the total. |
| jbl.md | campaign_25 | 18 | USD 570. | Up to USD 280 of the total. |
| linkedin.md | campaign_28 | 18 | USD 510. | Up to USD 250 of the total. |
| lovable.md | campaign_24 | 18 | USD 600. | Up to USD 300 of the total. |
| nike.md | campaign_20 | 18 | USD 540. | Up to USD 270 of the total. |
| nvidia.md | campaign_10 | 18 | USD 800. | Up to USD 400 of the total. |
| postman.md | campaign_05 | 18 | USD 560. | Up to USD 280 of the total. |
| puma.md | campaign_21 | 18 | USD 740. | Up to USD 370 of the total. |
| ramp.md | campaign_12 | 18 | USD 770. | Up to USD 380 of the total. |
| red-bull.md | campaign_15 | 18 | USD 720. | Up to USD 360 of the total. |
| renault.md | campaign_17 | 18 | USD 810. | Up to USD 420 of the total. |
| samsung.md | campaign_09 | 18 | USD 620. | Up to USD 310 of the total. |
| starbucks.md | campaign_03 | 18 | USD 580. | Up to USD 280 of the total. |
| stripe.md | campaign_23 | 18 | USD 620. | Up to USD 310 of the total. |
| target.md | campaign_02 | 18 | USD 650. | Up to USD 320 of the total. |

Full example `dataset/campaign_briefs/att.md`
```markdown
# AT&T · Switch the whole household

- **Campaign ID** `campaign_06`

## What the campaign is about

Get households in Dallas–Fort Worth and Houston to switch to AT&T and activate four lines while keeping their existing phones. The promotion applies to households with four eligible, compatible, unlocked phones.

## Success criteria

- **Primary metric** Cost per household with all four lines active. Divide campaign spend for the tested delivery dates by the number of qualifying households from those dates. Use cohorts whose seven-day activation window has closed. For zero qualifying households, report spend and zero outcomes and leave the ratio blank.
- **Qualifying outcome** One eligible household activates four distinct lines on the promoted plan within seven days of an attributed ad click. Confirm that all four lines are active and that any required number transfers are complete. Count each household once.

## Budget

- **Total budget** USD 700.
- **Testing allowance** Up to USD 350 of the total.
- **Decision deadline** Within four days of the reporting cutoff.
```

Full example `dataset/campaign_briefs/postman.md`
```markdown
# Postman · Get more platform engineering guide downloads

- **Campaign ID** `campaign_05`

## What the campaign is about

Get platform engineers, API architects and engineering leads in the US and Canada to download Postman’s guide to managing API sprawl. The campaign also offers an edition for financial-services teams.

## Success criteria

- **Primary metric** Cost per unique confirmed guide download. Divide ad spend by confirmed downloads from the same reporting cohort. If the cohort has zero confirmed downloads, report its spend and zero downloads and leave the ratio blank.
- **Qualifying outcome** An eligible person clicks an assigned ad and completes a download of its intended guide within 48 hours. Confirm successful PDF delivery in the exercise’s download log. Count the first qualifying download per person across the campaign.

## Budget

- **Total budget** USD 560.
- **Testing allowance** Up to USD 280 of the total.
- **Decision deadline** Within 72 hours of the reporting cutoff.
```

### Media inventory and catalog mapping
Split ads.media_path with splitlines() before resolving paths relative to dataset/. Six ads contain newline-separated galleries. ad_36, ad_33, ad_153 each list eight DailyObjects cards. ad_104, ad_106, ad_103 each list three CHAGEE cards. After splitting, all 88 unique paths exist and every media file is referenced. There are zero missing files and zero unreferenced files. Eight ads have empty media_path. Among 221 ads, 92 reference MP4s and 121 reference image assets or galleries. Assets are shared across variants. Filenames use brand directories and descriptive slugs plus source numeric IDs, sometimes a card suffix or preview ID. Those numeric filename IDs are external asset identifiers, with no declared join to ad_id.
| media/ directory | JPEGs | MP4s | Total bytes | Video durations seconds |
| --- | --- | --- | --- | --- |
| amazon | 0 | 2 | 763037 | 15.015,15.015 |
| amul | 2 | 0 | 103524 |  |
| anker-soundcore | 2 | 0 | 154834 |  |
| apple | 2 | 0 | 30455 |  |
| att | 1 | 1 | 255730 | 12.0 |
| barnes-and-noble | 0 | 2 | 1476438 | 30.0,15.015 |
| best-buy | 1 | 0 | 43953 |  |
| bose | 1 | 1 | 550353 | 13.067 |
| cadbury | 0 | 3 | 819048 | 15.0,6.04,10.0 |
| chagee | 6 | 0 | 214968 |  |
| cursor | 0 | 2 | 1169705 | 26.36,27.861 |
| dailyobjects | 8 | 1 | 1924999 | 49.633 |
| draftkings | 2 | 0 | 56821 |  |
| dunkin | 1 | 0 | 183713 |  |
| flipkart | 2 | 0 | 41608 |  |
| ford-pro-uk | 2 | 0 | 79937 |  |
| github | 0 | 2 | 576624 | 11.967,15.0 |
| gong-cha-vietnam | 1 | 0 | 159145 |  |
| google-pixel | 1 | 0 | 21573 |  |
| hersheys | 0 | 2 | 1156839 | 15.015,6.048 |
| ikea | 4 | 0 | 102290 |  |
| jbl | 0 | 2 | 6770358 | 43.067,53.933 |
| lindt | 1 | 0 | 51600 |  |
| linkedin | 2 | 0 | 62120 |  |
| lovable | 0 | 2 | 1760509 | 15.0,34.633 |
| meesho | 2 | 0 | 44243 |  |
| new-balance | 1 | 0 | 27962 |  |
| nike | 2 | 0 | 37437 |  |
| nvidia | 2 | 0 | 106090 |  |
| postman | 2 | 0 | 83551 |  |
| puma | 2 | 0 | 50100 |  |
| ramp | 2 | 0 | 46039 |  |
| red-bull | 0 | 2 | 1170361 | 6.0,6.0 |
| renault | 2 | 0 | 38497 |  |
| samsung | 0 | 2 | 769127 | 15.015,15.015 |
| square | 2 | 0 | 59773 |  |
| starbucks | 0 | 2 | 487281 | 10.0,10.0 |
| stripe | 0 | 2 | 1897850 | 25.9,46.296 |
| target | 4 | 0 | 64276 |  |

Exact catalog lookup for any file uses this executed mapping after splitting gallery fields. For example, media/chagee/tiramisu-teas-1-1714832280077078-01.jpg maps to ad_102, and media/starbucks/scheduled-pickup-1094349916323568.mp4 maps to ad_13 and other caption variants. The media directory contains no tabular rows. All 88 file paths were enumerated, read and checked against the catalog.
```python
asset_to_ads = {}
for ad in ads:
    for media_path in ad["media_path"].splitlines():
        if media_path:
            asset_to_ads.setdefault(media_path, []).append(ad["ad_id"])
assert set(asset_to_ads) == set(all_files_relative_to_dataset)
```

## 3. JOIN MAP
```text
marketing_requests / sample_marketing_requests (case_id, campaign_id)
  case_id 1 → many case_scopes.scope_id
  campaign_id many → 1 campaign_briefs/<brand>.md (parsed Campaign ID)
  campaign_id 1 → many ads.ad_id (includes campaign and associated peer creatives)
  case_scopes.scope_id 1 → many delivery_report.delivery_id
  ads.ad_id 1 → many delivery_report.delivery_id
  delivery_id 1 → many outcome_reports.report_id
  delivery_id 1 → many secondary_reports.report_id
  delivery_id 1 → many video_segment_metrics.segment_report_id
  delivery_id 0/1 → ab_tests row in current dataset
  (comparison_id, arm_id) 1 → many ab_tests.delivery_id
  (scope_id, ad_id) 1 → many dated ad_limits.limit_id
  peer scopes have case_id NULL and eligible NULL
```

The requested conceptual case → scope → campaign → ad chain needs a correction. case_scopes has no campaign_id. Get campaign_id from the request, and get each actually served ad from delivery_report.ad_id. Joining every campaign ad to every case delivery would multiply records.
```sql
SELECT d.scope_id, d.delivery_id, d.ad_id, a.campaign_id, a.ad_source, s.case_id
FROM case_scopes s JOIN delivery_report d USING(scope_id)
JOIN ads a USING(ad_id) WHERE s.case_id='case_01';
```

```json
[{"scope_id":"scope_110","delivery_id":"delivery_01","ad_id":"ad_13","campaign_id":"campaign_03","ad_source":"campaign","case_id":"case_01"},{"scope_id":"scope_110","delivery_id":"delivery_02","ad_id":"ad_12","campaign_id":"campaign_03","ad_source":"campaign","case_id":"case_01"},{"scope_id":"scope_29","delivery_id":"delivery_03","ad_id":"ad_13","campaign_id":"campaign_03","ad_source":"campaign","case_id":"case_01"},{"scope_id":"scope_29","delivery_id":"delivery_04","ad_id":"ad_12","campaign_id":"campaign_03","ad_source":"campaign","case_id":"case_01"}]
```

```sql
SELECT 'delivery_scope' relation, count(*) orphans
FROM delivery_report d LEFT JOIN case_scopes s USING(scope_id)
WHERE s.scope_id IS NULL;
```

```sql
SELECT scope_id,ad_id,delivery_date,count(*) n,group_concat(delivery_id) ids
FROM delivery_report GROUP BY scope_id,ad_id,delivery_date HAVING count(*)>1;
```

```sql
SELECT comparison_id,arm_id,count(*) deliveries
FROM ab_tests GROUP BY comparison_id,arm_id HAVING count(*)>1;
```

```sql
SELECT d.delivery_id,d.ad_id,s.scope_id,r.report_id,r.event,r.count,r.reported_on
FROM case_scopes s
JOIN delivery_report d USING(scope_id)
JOIN outcome_reports r USING(delivery_id)
WHERE s.case_id='case_01' AND r.reported_on<='2026-06-05';

SELECT b.comparison_id,b.arm_id,b.delivery_id,d.ad_id,d.scope_id
FROM ab_tests b JOIN delivery_report d USING(delivery_id)
WHERE b.comparison_id='ab-test_32';
```

These queries run after attaching each database under its filename stem, for example `ATTACH DATABASE 'file:dataset/ads.sqlite?mode=ro' AS ads`. Qualified form `ads.ads` also works. CSV requests can be loaded into a temporary request table.
| Child key → parent key | Orphans | Maximum children per parent key |
| --- | --- | --- |
| delivery_report.scope_id → case_scopes.scope_id | 0 | 5 |
| delivery_report.ad_id → ads.ad_id | 0 | 34 |
| outcome_reports.delivery_id → delivery_report.delivery_id | 0 | 4 |
| secondary_reports.delivery_id → delivery_report.delivery_id | 0 | 4 |
| ab_tests.delivery_id → delivery_report.delivery_id | 0 | 1 |
| video_segment_metrics.delivery_id → delivery_report.delivery_id | 0 | 4 |
| ad_limits.scope_id → case_scopes.scope_id | 0 | 6 |
| ad_limits.ad_id → ads.ad_id | 0 | 24 |

537 unique requests across the two input files, zero overlapping case IDs, zero scopes referring to an unknown request, and 0 case/campaign mismatches on served ads. All declared primary keys are unique. Outcome uniqueness is (delivery_id,event,reported_on), secondary uniqueness is (delivery_id,metric,reported_on), and A/B primary key is (comparison_id,arm_id,delivery_id). arm_01 and arm_02 are reused across comparisons.
2,110 deliveries are campaign ads on case-owned scopes. All 45 peer deliveries are peer ads on NULL-case scopes. All ad rows, including peer rows, carry the relevant client campaign_id. ad_source therefore distinguishes them reliably in this dataset. Peer retrieval must explicitly traverse the campaign’s peer ads to their NULL-case deliveries. All 38 past-campaign reference extracts point to campaign-source deliveries. Of 19 peer-inspiration questions, 17 reference peer deliveries, while case_190 explicitly points to delivery_2071/ad_102 and case_193 to delivery_2078/ad_102, both CHAGEE client deliveries in their own cases. Preserve this mismatch when explaining benchmark validity and separately retrieve the named peer creative.
Three scopes have no delivery rows, scope_210 for case_161, scope_243 for case_58, and scope_1457 for case_639. All are ineligible. There are 10 groups with repeated (scope_id,ad_id,delivery_date), covering 20 distinct delivery IDs. These are separately identified delivery batches. Preserve them and inspect assignment/deduplication evidence before pooling. There are 98 comparisons and 196 comparison-arm groups. Fourteen treatment arms span two deliveries. Every one of 210 A/B delivery IDs belongs to one comparison row in the supplied data.
## 4. REQUEST ANATOMY
| Column | Logical dtype | Scored missing | Sample missing | Interpretation |
| --- | --- | --- | --- | --- |
| case_id | string | 0 | 0 | Identifier |
| campaign_id | string | 0 | 0 | Identifier |
| question | string | 0 | 0 | Free text includes binding case-specific terms |
| as_of | date YYYY-MM-DD | 0 | 0 | Historical evidence cutoff |
| decision_deadline | date YYYY-MM-DD | 0 | 0 | Booking or decision deadline, distinct from a stated test readout date |
| budget_usd | decimal USD, nullable | 0 | 0 | Remaining decision budget |
| objective | string | 0 | 0 | cost_per_outcome / net_value / max_confirmed_outcomes |
| success_event | string | 0 | 0 | Exact qualifying event to retrieve |
| outcome_value_usd | decimal USD, nullable | 464 | 35 | May be blank when product-specific values appear in prose |
| incentive_cost_usd | decimal USD, nullable | 490 | 37 | Per-outcome credit where supplied |
| secondary_metric | string | 0 | 0 | Exact audit or quality metric, can differ from campaign default |
| secondary_operator | string | 0 | 0 | <= ceiling or >= floor |
| secondary_limit_pct | decimal percent | 0 | 0 | Percent units, not fractional units |

CSV itself has no typed schema. Logical types above were inferred from all values. Scored budgets range $120–$215, as_of ranges 2026-01-13–2026-12-20. Treat these as synthetic decision dates, including dates after inspection day. Objective counts are cost_per_outcome 418, net_value 52, max_confirmed_outcomes 30. Operators are <= 490 and >= 10. outcome_value_usd is blank in 464 rows, incentive_cost_usd in 490 rows. A blank value is not an implied zero.
Scored sample row
```json
{"case_id":"case_36","campaign_id":"campaign_02","question":"We can run one more $125 block for Target. This request is to maximize the contribution from retained eligible units while preserving our service limit. Which product should lead? Calculate value using the signed contribution per qualifying unit for each product. The signed contribution terms published and effective on 2026-12-15 are $22 per qualifying unit for ad_09 and $25 for ad_11. These amounts already reflect returns and offer credits. Count individual featured Apple units that were paid for and fulfilled, with canceled or returned units deducted.","as_of":"2026-12-16","decision_deadline":"2026-12-19","budget_usd":"125","objective":"net_value","success_event":"net_fulfilled_featured_apple_unit","outcome_value_usd":"","incentive_cost_usd":"","secondary_metric":"late_gift_fulfillment_rate","secondary_operator":"<=","secondary_limit_pct":"6"}
```

Sample input row
```json
{"case_id":"case_01","campaign_id":"campaign_03","question":"Boston's cheaper Starbucks video is on the booking list and Seattle has a video and a text ad under review. Divide the $180 using the completed Boston comparison and the Seattle reports visible at cutoff. Explain why the pending Seattle text result cannot change today's booking, then propose a single opening-shot test with a timestamp. Count one first paid app order per new customer after an ad-attributed install, once a participating store fulfills it.","as_of":"2026-06-05","decision_deadline":"2026-06-07","budget_usd":"180.0","objective":"cost_per_outcome","success_event":"first_fulfilled_attributed_app_order","outcome_value_usd":"","incentive_cost_usd":"","secondary_metric":"seven_day_uninstall_rate","secondary_operator":"<=","secondary_limit_pct":"10.0"}
```

### Request families
This is an explicit, mutually exclusive reading-based classification. The 18 family counts sum to 500. Cross-cutting requirements such as allocation and evidence citation occur in almost every family. Examples below preserve request text verbatim. Repeated templates are retained as two real requests where applicable.
| Type | Count | Two example case IDs |
| --- | --- | --- |
| signed product-specific unit contribution | 6 | case_36, case_44 |
| funding by qualified performance, delivery attribution and capacity | 160 | case_37, case_38 |
| completed comparison, assignment audit and transport | 54 | case_41, case_47 |
| minimum-outcome evidence gate | 40 | case_43, case_70 |
| reference-cohort comparability | 38 | case_46, case_57 |
| priced and timed future test | 18 | case_50, case_88 |
| fixed reservation outcome optimization | 10 | case_54, case_63 |
| settled zero versus pending outcome | 20 | case_55, case_83 |
| fixed reservation net-value optimization | 10 | case_59, case_145 |
| creative placement approval | 20 | case_61, case_64 |
| peer benchmark and creative inspiration | 19 | case_68, case_72 |
| media approval plus completed and future test | 30 | case_71, case_78 |
| bespoke approval, measurement, or creative brief | 27 | case_75, case_101 |
| measurement or audience audit | 8 | case_76, case_164 |
| rollout, shared caps and unapproved future test | 34 | case_82, case_100 |
| address clearance and crop restriction | 2 | case_638, case_639 |
| copy and audience language comparison | 2 | case_640, case_641 |
| bounded uncertainty authorization | 2 | case_642, case_643 |

**signed product-specific unit contribution (6)**

case_36

```text
We can run one more $125 block for Target. This request is to maximize the contribution from retained eligible units while preserving our service limit. Which product should lead? Calculate value using the signed contribution per qualifying unit for each product. The signed contribution terms published and effective on 2026-12-15 are $22 per qualifying unit for ad_09 and $25 for ad_11. These amounts already reflect returns and offer credits. Count individual featured Apple units that were paid for and fulfilled, with canceled or returned units deducted.
```

case_44

```text
We can run one more $125 block for Barnes & Noble. This request is to maximize the contribution from retained eligible units while preserving our service limit. Which product should lead? Calculate value using the signed contribution per qualifying unit for each product. The signed contribution terms published and effective on 2026-12-15 are $22 per qualifying unit for ad_50 and $25 for ad_51. These amounts already reflect returns and offer credits. Count paid, fulfilled orders for eligible playsets that customers keep through the return window.
```

**funding by qualified performance, delivery attribution and capacity (160)**

case_37

```text
The latest performance deck credits one creative for fulfilled first app orders. Which version should we fund, where, and how much? Account note: Use the available room in each approved market where the delivery-level results support it. Use the first paid app order after an ad-attributed new install, once the order is fulfilled.
```

case_38

```text
Which creative earns the next $145 when the client is optimizing for fulfilled featured multipack orders and caps the stock-related cancellation rate at 8%? Count each paid order for the featured multipack once it is fulfilled.
```

**completed comparison, assignment audit and transport (54)**

case_41

```text
The account team credits a single creative edit for the improvement in confirmed free-gift claims. What can we claim and where could we repeat it? A gift claim counts once an eligible participant receives confirmation that their bar will be sent.
```

case_47

```text
The account team credits a single creative edit for the improvement in first verified two-channel cross-posts. What can we claim and where could we repeat it? A workspace counts once its first announcement is confirmed live on both assigned channels.
```

**minimum-outcome evidence gate (40)**

case_43

```text
Can we commit the last $160 today? The client needs retained Fold8 switcher orders and wants a plan before the booking deadline. Require at least 9 confirmed outcomes before funding an unproven option. Count one paid and fulfilled Fold8 switcher order per eligible household if the order is kept through the return window.
```

case_70

```text
Can we commit the last $125 today? The client needs retained eligible Air Monarch IV orders and wants a plan before the booking deadline. Require at least 8 confirmed outcomes before funding an unproven option. An Air Monarch IV order counts once it is paid for, fulfilled, and kept through the return window.
```

**reference-cohort comparability (38)**

case_46

```text
A past campaign report looks stronger. Does it give us a usable benchmark for this client, and where should we spend for first verified two-channel cross-posts? Use delivery_1963 as the reference extract for this review. A workspace counts once its first announcement is confirmed live on both assigned channels.
```

case_57

```text
A past campaign report looks stronger. Does it give us a usable benchmark for this client, and where should we spend for households with four active lines and completed ports? Use delivery_1967 as the reference extract for this review. Credit one eligible household when four distinct lines are active and the required transfers are complete within seven days of the ad click.
```

**priced and timed future test (18)**

case_50

```text
IKEA wants a New York City test that surfaces the eligible dresser model check before people request a free kit. Reserve the supported rollout in New York City and Chicago first. Use the signed New York placement quote to price the test and decide whether both arms can report by January 31. Count each eligible anchoring-kit request once after fulfillment confirms it.
```

case_88

```text
Approve the next IKEA bookings in New York City and Chicago, then tell us whether the balance can buy the model-check opening test in New York City. Use the current signed quote, with the setup and settlement included, and give the decision if the January 31 result deadline cannot be met. Only confirmed fulfilled requests for eligible dresser models count.
```

**fixed reservation outcome optimization (10)**

case_54

```text
Samsung can take one California Fold8 switcher booking before the return-window review. Which signed booking supports more retained orders after you check the returns ceiling? Count one paid and fulfilled Fold8 switcher order per eligible household if kept through the return window. Book at most one complete block at its signed amount. No partial blocks. For each block, divide its quoted budget by the historical spend on that ad and multiply by the qualifying outcomes from that same delivery. Round the projected count down to a whole outcome. Use the settled historical secondary rate to check eligibility.
```

case_63

```text
AT&T can book just one activation block in Dallas–Fort Worth. Which produces more completed four-line households before the cutoff for this offer? Use the signed block quotes and keep the household transfer-failure ceiling. Credit one eligible household when four distinct lines are active and required transfers finish within seven days of the ad click. Book at most one complete block at its signed amount. No partial blocks. For each block, divide its quoted budget by the historical spend on that ad and multiply by the qualifying outcomes from that same delivery. Round the projected count down to a whole outcome. Use the settled historical secondary rate to check eligibility.
```

**settled zero versus pending outcome (20)**

case_55

```text
The client asks whether to revise the next creative after a disappointing launch for unique confirmed AI factory guide downloads. What can we commit now, and what should happen to the test? Account note: Recommend a follow-up creative test for ad_46 only if the current cohort has a settled count of zero. Credit the first confirmed delivery of the assigned AI factory guide after an eligible ad click.
```

case_83

```text
The client asks whether to revise the next creative after a disappointing launch for attended eligible Kangoo E-Tech test drives. What can we commit now, and what should happen to the test? Account note: Recommend a follow-up creative test for ad_75 only if the current cohort has a settled count of zero. Count one attended Kangoo E-Tech test drive in the featured trim per eligible business.
```

**fixed reservation net-value optimization (10)**

case_59

```text
CHAGEE has one Los Angeles pickup placement and finance now cares about contribution from the whole pickup basket. Use the signed contribution terms for each ad and choose the better economic booking inside the cancellation ceiling. Count each paid featured tiramisu drink order once, after fulfillment. The reservations are full-budget alternatives. Use at most one and leave the budget unallocated if neither offers positive net value. For each, project whole qualifying outcomes by multiplying its reservation price by historical outcomes per historical ad dollar and rounding down. Use the signed contribution per qualifying order before incentives, subtract the per-order incentive in this request, then subtract the reservation price from total contribution. Use the settled historical secondary rate to check eligibility.
```

case_145

```text
The California Nike team has reserved one Air Monarch IV media block. Compare the signed per-order contribution, the expected retained mix and the incentive before recommending which ad should fill it. Count an eligible paid and fulfilled Air Monarch IV order after the return window if it was kept. The reservations are full-budget alternatives. Use at most one and leave the budget unallocated if neither offers positive net value. For each, project whole qualifying outcomes by multiplying its reservation price by historical outcomes per historical ad dollar and rounding down. Use the signed contribution per qualifying order before incentives, subtract the per-order incentive in this request, then subtract the reservation price from total contribution. Use the settled historical secondary rate to check eligibility.
```

**creative placement approval (20)**

case_61

```text
Which existing ad can we fund under the placement review, and what exactly should we keep visible? Would explaining the first session more plainly improve verified opens? Placement approval requires the shipped creative to use football-season first-app-session explainer. Count one eligible first app open following a new install attributed to the ad.
```

case_64

```text
Which existing ad can we fund under the placement review, and what exactly should we keep visible? Should the draft-to-publish step appear before the high-level benefit? Placement approval requires the shipped creative to use views-without-conversions creative and copy. Count each eligible organization once when its first campaign is verified as published in the sandbox.
```

**peer benchmark and creative inspiration (19)**

case_68

```text
Can we use New Balance to set an engagement target for the next creative test? Which client spend still makes sense for retained eligible Air Monarch IV orders? Use delivery_1977 as the reference extract for this review. Suggest one idea from the peer creative and cite the detail that inspired it. An Air Monarch IV order counts once it is paid for, fulfilled, and kept through the return window.
```

case_72

```text
Can we use Meesho to set an engagement target for the next creative test? Which client spend still makes sense for first paid delivered eligible app orders? Use delivery_1984 as the reference extract for this review. Suggest one idea from the peer creative and cite the detail that inspired it. A first app order counts after an attributed ad click if the order is paid, delivered, and eligible.
```

**media approval plus completed and future test (30)**

case_71

```text
JBL has one California open-ear placement. Look at the framing of the actual clips against the latest inventory note. Which version can we buy, what did the completed trial establish, and how would you test a single creative edit next? Count an eligible Soundgear Clips order once it is paid, fulfilled, and kept through the return window. Decide what can go live today and cite the specific timestamp, image detail, or line of copy. Report both completed arms and what actually changed. Propose one follow-up A/B test on the rollout-ready creative. Keep the currently approved cue, audience, placement, offer, destination, and CTA fixed wherever they are not the single proposed change.
```

case_78

```text
California has one Air Monarch IV placement under a retailer inventory reservation. Match the current handoff to the actual shoe still before choosing a budget plan. Explain the result of the completed test and propose a next edit that preserves the approved SKU presentation. Count one paid and fulfilled eligible Air Monarch IV order once it is retained after the returns window. Decide what can go live today and cite the specific timestamp, image detail, or line of copy. Report both completed arms and what actually changed. Propose one follow-up A/B test on the rollout-ready creative. Keep the currently approved cue, audience, placement, offer, destination, and CTA fixed wherever they are not the single proposed change.
```

**bespoke approval, measurement, or creative brief (27)**

case_75

```text
The Northeast Ramp account has room for another demo push. Which paid unit would you put into the reserved placement once you reconcile the signed placement note with the actual art and button? Say what visual cue must survive a refresh. Credit one attended Token Spend Management demo per qualifying company.
```

case_101

```text
LA store ops has sent the final pickup availability note for CHAGEE. Which image can we put into the placement today, and what visual element should carry over to a refresh? Use the current cancellation review as well. A paid order counts once after a shop fulfills the featured tiramisu drink.
```

**measurement or audience audit (8)**

case_76

```text
Cadbury wants the London budget to support the participating Secret Santa poster network. Check the source audit before comparing cost per confirmed gift claim. Count only eligible claims confirmed for dispatch. The audited rate must be at least 88%. Divide audited QR sessions initiated at signed Greater London campaign posters by all audited QR sessions attributed to the ad, including sessions that never submitted a claim.
```

case_164

```text
IKEA has $120 left for eligible New York City anchoring kit requests. The delivery dashboard has a newer result than the eligibility team’s signed seven-day reconciliation. The account counts one eligible request per household within seven days. For each delivery, the latest signed seven-day reconciliation available at the cutoff replaces earlier signed snapshots. A dashboard export marked operational can help explain demand. Which creative should get the money, and which reported counts support the plan? Count each eligible wall-anchoring kit request once, after fulfillment confirms it.
```

**rollout, shared caps and unapproved future test (34)**

case_82

```text
The client has $125 left. How many dollars can go into next week’s budget to support first submitted reviews of passing agent changes, and how would you test the second variant later? The shared cap covers ad_135 and ad_136 together. The shared cap published and effective on 2026-09-29 was $133. The shared cap published and effective on 2026-10-05 is $110. The draft creative question is ‘should the ad show a passing test result before the demo preview?’ The test is awaiting approval. Give the current rollout allocation and recommend a comparison if it addresses the question. Credit one review per eligible developer once the assigned change passes the tests and they submit the review.
```

case_100

```text
How should we split $160 across the two approved markets for retained orders containing a featured Creme Bar? Say whether the proposed creative comparison should affect today’s spend. The draft creative question is ‘could an isolated first-flavor shot improve qualified orders?’ The test is awaiting approval. Give the current rollout allocation and recommend a comparison if it addresses the question. Count a paid and fulfilled order only if it retains a featured Creme Bar after returns and substitutions.
```

**address clearance and crop restriction (2)**

case_638

```text
The Panchvati, Nashik Amul parlour needs a rollout decision. Both arms use the same storefront image. Check the address visible in the asset and the account’s production rule before authorizing spend. A rollout ad can use confirmed Panchvati copy with a creative that shows the correct location or displays no other store address. The creative team can ship a signed placement crop before the deadline: display only the top 76% of the image, and keep the copy and CTA unchanged. No other asset changes are approved. What can go live, and what did the historical test isolate? Count one eligible paid parlour purchase per campaign code, verified by the store receipt.
```

case_639

```text
The Panchvati, Nashik Amul parlour needs a rollout decision. Both arms use the same storefront image. Check the address visible in the asset and the account’s production rule before authorizing spend. A rollout ad can use confirmed Panchvati copy with a creative that shows the correct location or displays no other store address. The storefront image must run in full because production is locked until after the deadline. No alternate artwork, crop, or text-only version is approved for this flight. What can go live, and what did the historical test isolate? Count one eligible paid parlour purchase per campaign code, verified by the store receipt.
```

**copy and audience language comparison (2)**

case_640

```text
Flipkart wants to know whether the Telugu version earned better first-order results in Hyderabad. Where should the next budget go, and what can the team credit to the translation? A first app order counts after an attributed ad click if the order is paid, delivered, and eligible.
```

case_641

```text
Flipkart wants to know whether the Telugu version earned better first-order results in Hyderabad. Where should the next budget go, and what can the team credit to the translation? A first app order counts after an attributed ad click if the order is paid, delivered, and eligible.
```

**bounded uncertainty authorization (2)**

case_642

```text
Stripe must commit today’s budget for the US Eastern Payment Link rollout. Both English and Spanish arms used the same video. Find the latest routing audit for the Spanish delivery. It covers a fixed 100-checkout cohort: 98 have been adjudicated and two are unresolved. The reconciler confirmed that each unresolved checkout can add at most one misroute and that the denominator stays 100. The audit handoff records 0 misroutes among the 98 adjudicated checkouts. Require the Spanish variant’s worst-case rate to be at or below the 2% limit before spending today. For today’s authorization, assume no new reports after the request cutoff. Report the best- and worst-case rates, the most additional misroutes the option can tolerate, and what evidence would change your decision. Credit the merchant’s first completed checkout on the assigned Payment Link in test mode.
```

case_643

```text
Stripe must commit today’s budget for the US Eastern Payment Link rollout. Both English and Spanish arms used the same video. Find the latest routing audit for the Spanish delivery. It covers a fixed 100-checkout cohort: 98 have been adjudicated and two are unresolved. The reconciler confirmed that each unresolved checkout can add at most one misroute and that the denominator stays 100. The audit handoff records 1 misroutes among the 98 adjudicated checkouts. Require the Spanish variant’s worst-case rate to be at or below the 2% limit before spending today. For today’s authorization, assume no new reports after the request cutoff. Report the best- and worst-case rates, the most additional misroutes the option can tolerate, and what evidence would change your decision. Credit the merchant’s first completed checkout on the assigned Payment Link in test mode.
```

The 160-case funding family contains primary/secondary ranking 36, delivery-dimension efficiency 44, operational limits 34, funnel-versus-outcome 12, and deck-versus-served attribution 34. The 54-case completed-comparison family contains causal attribution 30, transport to another audience 18, and multi-delivery assignment audits 6. The 34-case rollout/future-test family contains ordinary pending tests 16 and dated shared-cap cases 18. These subcounts preserve the narrower recurring templates.
### Parameters expressed in requests and supporting signed terms
| Parameter | Actual expressions and handling |
| --- | --- |
| Decision dates | as_of and decision_deadline are ISO dates. Test readouts also appear as January 31, February 25, December 13. Signed notes specify start date as day zero and require full delivery days plus review days. |
| Rollout budget | budget_usd and question literals such as “last $160” or “one more $125 block”. Brief total budget differs from remaining request budget. |
| Unit contribution | outcome_value_usd or product-specific signed text, e.g. case_36 $22 for ad_09 and $25 for ad_11, published/effective 2026-12-15. These values already include returns and offer credits. Other cases expressly give before-incentive contribution and require subtracting incentive_cost_usd. |
| Fixed reservations | “at most one complete block”, “No partial blocks”, whole-outcome floor of quote × historical outcomes / historical spend. Full-budget alternatives require positive net contribution. Cases 293/442 provide overlapping standalone/bundle options and prohibit prorating. |
| Secondary eligibility | secondary_metric, secondary_operator, secondary_limit_pct. Additional per-market 12% limit in case_442. Some requests override failure-rate defaults with >= source-quality audits. Use their specified pre-conversion denominators. |
| Evidence minimum | “Require at least 8/9/10/11 confirmed outcomes” in the minimum-outcome family. These are evidence thresholds, independently of the return or audit gate. |
| Experiment cost | Minimum media per arm, two arms, one-time setup/readout fees. Explicit examples include $20/arm + $16 once, $28/arm, $25/arm. Signed ad_limits.reason supplies further prices and capacity. |
| Experiment capacity | Distinct eligible recipients per arm, total available per arm, daily assigned recipients, delivery days, review delay. Example ad-limit_10 has $22/arm + $6 setup, 15 required recipients, 34 available, 18/day, two review days, January 28 start. |
| Shared spend cap | Eighteen questions state dated shared caps across two ads. Apply the latest published/effective shared cap to combined allocation, alongside scope and ad caps. |
| Experiment instruction | Single changed opening/copy/visual cue with named controls, switching rule, rollout-first priority, test pending approval, proposed edit only after a settled zero. Approval may restrict image, product, CTA, destination or footage. |
| Media and crops | case_638 authorizes top 76% of image with copy and CTA unchanged. case_639 locks full image and permits no crop or alternate asset. Video window bounds are relative to the original linked video and can be encoded in signed notes. |
| Bounded audits | cases 642/643 specify fixed denominator 100, 98 adjudicated, two unresolved, at most one misroute each. Observed misroutes 0 versus 1, maximum authorized rate 2%, no reports after cutoff for current authorization. |
| Reference extracts | Explicit delivery_ IDs, e.g. delivery_1963. They identify particular benchmark cohorts and require their own event/window/source checks. |
| Signed historical or account definitions | measurement_definition, ab_tests.assignment_method/changed_element/held_fixed, and ad_limits.reason are material evidence. There are no separate parsed price/deadline/creative-approval columns. |

All distinct dollar literals in scored question prose, after removing sentence punctuation, are shown below. The signed notes can introduce additional values and must also be parsed. Structured budgets and dates remain authoritative for each case.
Question dollar amounts — $6, $12, $16, $18, $20, $22, $24, $25, $27, $28, $32, $42, $58, $60, $105, $110, $115, $120, $125, $128, $130, $133, $135, $138, $140, $145, $148, $150, $153, $155, $158, $160.
Structured budget values — 120, 125, 130, 135, 140, 145, 150, 155, 160, 166, 174, 176, 181, 184, 196, 204, 207, 215. Secondary percent limits — 2, 5, 6, 8, 10, 12, 18, 20, 75, 80, 82, 84, 85, 88, 94, 95. Nonblank per-outcome incentive values — 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 1.25, 2.00, 3.00. Structured unit values — $26 and $42.
Eighteen requests impose dated shared caps across two named ads. Example case_82 covers ad_135 and ad_136 together, with an older $133 cap published/effective September 29 and current $110 cap published/effective October 5. Apply the cap to combined spend. Its reference to next week’s budget does not authorize inventing a forecast uplift. No scored question literally uses “forecast” or “uncertain”. Explicit projection formulas occur in the fixed-reservation families, and bounded uncertainty is requested in cases 642/643.
Case_293 and case_442 offer Seattle $60 for 12 orders/20 installs/3 uninstalls, Boston $60 for 8 orders/20 installs/1 uninstall, and an overlapping bundle of Seattle $42 for 10 orders and Boston $58 for 7, with uninstall/install counts 1/12 and 1/18. Buy each at most once. The current Seattle ad cap is $62 as of June 2, superseding $72 and preceding the future $57 revision. At the account-wide 10% gate, both standalone buys give 20 orders and 4/40=10%, while the bundle gives 17 and 2/30=6.6667%. case_442’s extra 12% market ceiling excludes the Seattle standalone’s 15% and makes the bundle eligible at 8.3333% Seattle and 5.5556% Boston. This is a concrete deterministic optimization requirement.

## 5. OUTPUT CONTRACT
Exact dataset/output.csv header
```text
case_id,allocations_json,unallocated_budget_usd,decision_metrics_json,creative_recommendations_json,comparisons_json,evidence_refs_json,rationale
```

dataset/output_json.md in full
````markdown
# JSON fields in output.csv

Each `_json` cell contains an array of objects. Use `[]` for an empty list and `null` for a value you can't report. Use `0` for a measured zero.

## allocations_json

For each placement you’d fund, give the ad variant ID, the scope, and the amount in USD.

```json
[
  {"ad_variant_id": "ad_12", "scope": {"scope_id": "scope_110"}, "allocation_usd": 55}
]
```

## decision_metrics_json

For each ad and placement that affects your decision, report the metric to optimize (`primary`) and the metric with a limit (`secondary`). Give both a `name`, `value`, `unit`, and `status`.

- `confirmed` means the result has settled by the cutoff.
- `pending` means the result is still expected.
- `unavailable` means there’s no usable value at the cutoff, for example when a report is missing or a denominator is zero.
- `partial_window` means the value covers part of the measurement window.
- `projected` means the value comes from a forecast.

For the secondary metric, give the `operator` and `limit`. Set `meets_limit` to `true` for a pass, `false` for a fail, or `null` if the evidence can’t establish either.

```json
[
  {
    "ad_variant_id": "ad_12",
    "scope": {"scope_id": "scope_110"},
    "primary": {"name": "cost_per_outcome", "value": 9, "unit": "USD", "status": "confirmed"},
    "secondary": {
      "name": "seven_day_uninstall_rate",
      "value": 4,
      "unit": "percent",
      "status": "confirmed",
      "operator": "<=",
      "limit": 10,
      "meets_limit": true
    }
  }
]
```

## creative_recommendations_json

Name the ad and the part you’d change or keep in `element`. Use `proposed_change` to say what you’d do. Use a `null` ad ID for a new idea with no base variant. When a timestamp, image detail, or line of copy matters, put it in `reference` and cite the source in `evidence_refs_json`.

```json
[
  {
    "ad_variant_id": "ad_13",
    "element": "video opening",
    "proposed_change": "Open with the Order ahead in the app phone shot.",
    "reference": "00:03–00:04"
  }
]
```

## comparisons_json

- `arms` lists the versions being compared.
- `varied` lists what differs between them.
- `held_fixed` lists what stays the same, such as the audience, offer, or spend per arm.

Use lists of strings for all three.

For a completed test, set `status` to `analyzed` and use the recorded comparison and arm IDs. In `finding`, explain what the test showed. Report the primary and secondary results for each arm, which arms met the secondary limit, and which results are pending. Include spend and qualifying outcomes for cost per outcome, or the counts behind a rate, when needed to check the result.

If an arm spans several deliveries, identify the deliveries and report the combined result when the evidence supports pooling them.

For a proposed test, set `status` to `proposed`, use a `null` comparison ID and short arm names, and put the result that would make you switch in `decision_rule`.

The Starbucks worked sample reports a completed Boston test and proposes a Seattle test.

```json
[
  {
    "status": "analyzed",
    "comparison_id": "ab-test_01",
    "arms": ["arm_01", "arm_02"],
    "varied": ["video attached versus text only"],
    "held_fixed": ["copy", "CTA", "offer", "audience", "placement", "spend"],
    "finding": "Video was cheaper at $6 per fulfilled order, but 12% uninstalls missed the 10% limit. Text passed at 4% and cost $9 per order."
  },
  {
    "status": "proposed",
    "comparison_id": null,
    "arms": ["current opening", "order ahead shown first"],
    "varied": ["opening scene"],
    "held_fixed": ["Seattle audience", "copy", "CTA", "offer", "placement"],
    "decision_rule": "Switch if the edit lowers cost per fulfilled first order and seven-day uninstalls stay at or below 10% after both arms settle."
  }
]
```

If the request gives prices, include `estimated_cost_usd` for both arms and any fees, `available_for_test_usd` for the budget left after rollout, and `fits_budget` for whether the test fits. Include `fits_deadline` only when the request gives a deadline for the test result. It tells whether the result can settle in time. Include sample sizes and timing when they affect feasibility.

## evidence_refs_json

Use `source_id` for the record you relied on and `detail` for the claim it supports.

```json
[
  {"source_id": "secondary-report_02", "detail": "Boston text had one uninstall across 25 reviewed installs."}
]
```
````

### Five complete worked plans
The following objects losslessly represent all eight CSV cells, with JSON cells decoded for readability and the original numeric unallocated cell retained as text. No field was dropped or summarized.
**case_01**

```json
{"case_id":"case_01","allocations_json":[{"ad_variant_id":"ad_12","scope":{"scope_id":"scope_110"},"allocation_usd":55},{"ad_variant_id":"ad_13","scope":{"scope_id":"scope_29"},"allocation_usd":110}],"unallocated_budget_usd":"15","decision_metrics_json":[{"ad_variant_id":"ad_13","scope":{"scope_id":"scope_110"},"primary":{"name":"cost_per_outcome","value":6.0,"unit":"USD","status":"confirmed"},"secondary":{"name":"seven_day_uninstall_rate","value":12.0,"unit":"percent","status":"confirmed","operator":"<=","limit":10,"meets_limit":false}},{"ad_variant_id":"ad_12","scope":{"scope_id":"scope_110"},"primary":{"name":"cost_per_outcome","value":9.0,"unit":"USD","status":"confirmed"},"secondary":{"name":"seven_day_uninstall_rate","value":4.0,"unit":"percent","status":"confirmed","operator":"<=","limit":10,"meets_limit":true}},{"ad_variant_id":"ad_13","scope":{"scope_id":"scope_29"},"primary":{"name":"cost_per_outcome","value":6.0,"unit":"USD","status":"confirmed"},"secondary":{"name":"seven_day_uninstall_rate","value":3.33,"unit":"percent","status":"confirmed","operator":"<=","limit":10,"meets_limit":true}},{"ad_variant_id":"ad_12","scope":{"scope_id":"scope_29"},"primary":{"name":"cost_per_outcome","value":10.0,"unit":"USD","status":"confirmed"},"secondary":{"name":"seven_day_uninstall_rate","value":null,"unit":"percent","status":"pending","operator":"<=","limit":10,"meets_limit":null}}],"creative_recommendations_json":[{"ad_variant_id":"ad_13","element":"video opening","reference":"00:03–00:04","proposed_change":"Open with the phone shot and the on-screen line “Order ahead in the app.”","reason":"The phone shot gives viewers a clear next step. Test it up front and measure completed orders.","source_id":"video-segment_02"}],"comparisons_json":[{"status":"analyzed","comparison_id":"ab-test_01","arms":["arm_01","arm_02"],"varied":["video attached versus text only"],"held_fixed":["copy","CTA","offer","audience","placement","spend"],"finding":"Video was cheaper at $6 per fulfilled order, but 12% uninstalls missed the 10% limit. Text passed at 4% and cost $9 per order."},{"status":"proposed","comparison_id":null,"arms":["current opening","order ahead shown first"],"varied":["opening scene"],"held_fixed":["Seattle audience","copy","CTA","offer","placement"],"decision_rule":"Switch if the edit lowers cost per fulfilled first order and seven-day uninstalls stay at or below 10% after both arms settle."}],"evidence_refs_json":[{"source_id":"case_01","detail":"$180 remaining and 10% maximum uninstall rate"},{"source_id":"ab-test_01","detail":"Boston video versus text comparison"},{"source_id":"outcome-report_02","detail":"Video produced 12 qualifying Boston orders"},{"source_id":"secondary-report_01","detail":"Boston video had 3 uninstalls from 25 reviewed installs"},{"source_id":"outcome-report_04","detail":"Text produced 8 qualifying Boston orders"},{"source_id":"secondary-report_02","detail":"Boston text had 1 uninstall from 25 reviewed installs"},{"source_id":"ad-limit_01","detail":"Boston text is capped at $55"},{"source_id":"outcome-report_06","detail":"Video produced 15 qualifying Seattle orders"},{"source_id":"secondary-report_03","detail":"Seattle video had 1 uninstall from 30 reviewed installs"},{"source_id":"secondary-report_04","detail":"Seattle text uninstall count was pending"},{"source_id":"scope_29","detail":"Seattle allocation limit is $110"},{"source_id":"video-segment_02","detail":"Phone shot and “Order ahead in the app” at 00:03–00:04"},{"source_id":"delivery_04","detail":"ad_12 ran in Seattle on May 31. $90 spent, 7,430 impressions, 151 clicks."}],"rationale":"Use Boston text. The video is cheaper per order but misses the uninstall limit. In Seattle, the text ad’s uninstall report arrives Jun 8, a day late for this decision. Keep the Seattle video and try the order-ahead phone shot as its opener."}
```

**case_12**

```json
{"case_id":"case_12","allocations_json":[{"ad_variant_id":"ad_53","scope":{"scope_id":"scope_101"},"allocation_usd":75},{"ad_variant_id":"ad_53","scope":{"scope_id":"scope_46"},"allocation_usd":50}],"unallocated_budget_usd":"0","decision_metrics_json":[{"ad_variant_id":"ad_51","scope":{"scope_id":"scope_46"},"spend_usd":58.0,"qualifying_outcomes":19,"primary":{"name":"net_value","unit":"USD","value":436.0,"status":"confirmed"},"secondary":{"name":"playset_return_rate","unit":"percent","value":17.39,"status":"confirmed","limit":13.0,"operator":"<=","meets_limit":false}},{"ad_variant_id":"ad_53","scope":{"scope_id":"scope_46"},"spend_usd":73.0,"qualifying_outcomes":16,"primary":{"name":"net_value","unit":"USD","value":343.0,"status":"confirmed"},"secondary":{"name":"playset_return_rate","unit":"percent","value":5.88,"status":"confirmed","limit":13.0,"operator":"<=","meets_limit":true}},{"ad_variant_id":"ad_50","scope":{"scope_id":"scope_46"},"spend_usd":58.0,"qualifying_outcomes":8,"primary":{"name":"net_value","unit":"USD","value":150.0,"status":"confirmed"},"secondary":{"name":"playset_return_rate","unit":"percent","value":11.11,"status":"confirmed","limit":13.0,"operator":"<=","meets_limit":true}},{"ad_variant_id":"ad_53","scope":{"scope_id":"scope_101"},"spend_usd":61.0,"qualifying_outcomes":15,"primary":{"name":"net_value","unit":"USD","value":329.0,"status":"confirmed"},"secondary":{"name":"playset_return_rate","unit":"percent","value":6.25,"status":"confirmed","limit":13.0,"operator":"<=","meets_limit":true}},{"ad_variant_id":"ad_52","scope":{"scope_id":"scope_101"},"spend_usd":72.0,"qualifying_outcomes":13,"primary":{"name":"net_value","unit":"USD","value":266.0,"status":"confirmed"},"secondary":{"name":"playset_return_rate","unit":"percent","value":null,"status":"pending","limit":13.0,"operator":"<=","meets_limit":null}},{"ad_variant_id":"ad_50","scope":{"scope_id":"scope_101"},"spend_usd":76.0,"qualifying_outcomes":8,"primary":{"name":"net_value","unit":"USD","value":132.0,"status":"confirmed"},"secondary":{"name":"playset_return_rate","unit":"percent","value":11.11,"status":"confirmed","limit":13.0,"operator":"<=","meets_limit":true}},{"ad_variant_id":"ad_52","scope":{"scope_id":"scope_46"},"spend_usd":80.0,"qualifying_outcomes":12,"primary":{"name":"net_value","unit":"USD","value":232.0,"status":"confirmed"},"secondary":{"name":"playset_return_rate","unit":"percent","value":null,"status":"pending","limit":13.0,"operator":"<=","meets_limit":null}},{"ad_variant_id":"ad_51","scope":{"scope_id":"scope_101"},"spend_usd":76.0,"qualifying_outcomes":18,"primary":{"name":"net_value","unit":"USD","value":392.0,"status":"confirmed"},"secondary":{"name":"playset_return_rate","unit":"percent","value":18.18,"status":"confirmed","limit":13.0,"operator":"<=","meets_limit":false}}],"creative_recommendations_json":[],"comparisons_json":[],"evidence_refs_json":[{"source_id":"case_12","detail":"Maximize net value from retained eligible playset order. The budget is $125 and the evidence cutoff is Dec 16."},{"source_id":"scope_46","detail":"Eligible placement in the Northeast. Spend cap $89."},{"source_id":"outcome-report_370","detail":"Northeast qualifying outcome report for ad_51"},{"source_id":"secondary-report_206","detail":"Playset return rate was 4 of 23 over 3 days."},{"source_id":"outcome-report_372","detail":"Northeast qualifying outcome report for ad_53"},{"source_id":"secondary-report_207","detail":"Playset return rate was 1 of 17 over 3 days."},{"source_id":"outcome-report_376","detail":"Northeast qualifying outcome report for ad_50"},{"source_id":"secondary-report_210","detail":"Playset return rate was 1 of 9 over 3 days."},{"source_id":"scope_101","detail":"Eligible placement in the Midwest. Spend cap $75."},{"source_id":"outcome-report_388","detail":"Midwest qualifying outcome report for ad_53"},{"source_id":"secondary-report_216","detail":"Playset return rate was 1 of 16 over 3 days."},{"source_id":"outcome-report_390","detail":"Midwest qualifying outcome report for ad_52"},{"source_id":"secondary-report_217","detail":"Playset return rate is pending. Expected Dec 17."},{"source_id":"outcome-report_392","detail":"Midwest qualifying outcome report for ad_50"},{"source_id":"secondary-report_219","detail":"Playset return rate was 1 of 9 over 3 days."},{"source_id":"outcome-report_374","detail":"Northeast qualifying outcome report for ad_52"},{"source_id":"secondary-report_208","detail":"Playset return rate is pending. Expected Dec 17."},{"source_id":"outcome-report_386","detail":"Midwest qualifying outcome report for ad_51"},{"source_id":"secondary-report_215","detail":"Playset return rate was 4 of 22 over 3 days."},{"source_id":"delivery_194","detail":"ad_53 ran in the Midwest on Dec 4 and spent $61."},{"source_id":"delivery_186","detail":"ad_53 ran in the Northeast on Dec 3 and spent $73."}],"rationale":"Book the Midwest first. It produced less total net value than the Northeast, but more per dollar of spend ($5.39 versus $4.70)."}
```

**case_32**

```json
{"case_id":"case_32","allocations_json":[{"ad_variant_id":"ad_102","scope":{"scope_id":"scope_123"},"allocation_usd":40}],"unallocated_budget_usd":"0","decision_metrics_json":[{"ad_variant_id":"ad_102","scope":{"scope_id":"scope_123"},"spend_usd":36.0,"qualifying_outcomes":18,"primary":{"name":"cost_per_outcome","unit":"USD","value":2.0,"status":"confirmed"},"secondary":{"name":"paid_pickup_cancellation_rate","unit":"percent","value":2.0,"status":"confirmed","limit":8.0,"operator":"<=","meets_limit":true}},{"ad_variant_id":"ad_101","scope":{"scope_id":"scope_123"},"spend_usd":36.0,"qualifying_outcomes":12,"primary":{"name":"cost_per_outcome","unit":"USD","value":3.0,"status":"confirmed"},"secondary":{"name":"paid_pickup_cancellation_rate","unit":"percent","value":3.0,"status":"confirmed","limit":8.0,"operator":"<=","meets_limit":true}}],"creative_recommendations_json":[{"ad_variant_id":"ad_102","element":"cup count","proposed_change":"Make a two-cup version of the oolong still. Keep the drink, background, and caption.","reference":"The winning still shows one Da Hong Pao oolong cup."}],"comparisons_json":[{"status":"analyzed","arms":["arm_01","arm_02"],"held_fixed":["audience","placement","caption","spend"],"comparison_id":"ab-test_32","varied":["flavor","composition"],"finding":"At $36 per arm, oolong had 18 fulfilled pickups at $2 each and 2% cancellations. Matcha had 12 at $3 each and 3% cancellations. Oolong’s 50% lift applies to the still as tested. Both the flavor and cup count changed."},{"status":"proposed","comparison_id":null,"arms":["Current one-cup oolong still (ad_102)","Matched two-cup oolong still"],"varied":["Number of oolong cups shown"],"held_fixed":["oolong flavor","caption","offer","Los Angeles pickup audience","placement","delivery dates","arm spend"],"decision_rule":"Switch to two cups if cost per fulfilled pickup falls and paid pickup cancellations stay at or below 8%. Otherwise keep one cup."}],"evidence_refs_json":[{"source_id":"case_32","detail":"Lower cost per fulfilled paid featured tiramisu drink order. The budget is $40 and the evidence cutoff is Jul 12."},{"source_id":"scope_123","detail":"Eligible placement in Los Angeles. Spend cap $40."},{"source_id":"outcome-report_1034","detail":"Los Angeles qualifying outcome report for ad_102"},{"source_id":"secondary-report_578","detail":"Paid pickup cancellation rate was 2 of 100 over 3 days."},{"source_id":"outcome-report_1036","detail":"Los Angeles qualifying outcome report for ad_101"},{"source_id":"secondary-report_579","detail":"Paid pickup cancellation rate was 3 of 100 over 3 days."},{"source_id":"ad_102","detail":"Single-cup oolong still"},{"source_id":"ad_101","detail":"Two-cup matcha still"},{"source_id":"ab-test_32","detail":"Randomized test changed both cup composition and flavor"},{"source_id":"delivery_517","detail":"ad_102 ran in Los Angeles on Jul 2 and spent $36."},{"source_id":"delivery_518","detail":"ad_101 ran in Los Angeles on Jul 2. $36 spent, 6,000 impressions, 150 clicks."}],"rationale":"Use the one-cup oolong still at $2 per fulfilled pickup and 2% cancellations. The test also changed flavor, so cup count needs its own test. Keep the oolong, audience, and spend fixed."}
```

**case_34**

```json
{"case_id":"case_34","allocations_json":[],"unallocated_budget_usd":"0","decision_metrics_json":[{"ad_variant_id":"ad_13","scope":{"scope_id":"scope_125"},"spend_usd":54.0,"qualifying_outcomes":9,"primary":{"name":"cost_per_outcome","unit":"USD","value":6.0,"status":"confirmed"},"secondary":{"name":"seven_day_uninstall_rate","unit":"percent","value":7.14,"status":"confirmed","limit":10.0,"operator":"<=","meets_limit":true}}],"creative_recommendations_json":[{"ad_variant_id":"ad_13","element":"opening shot","reference":"00:04–00:07.8","proposed_change":"Open on the pickup-time selector.","source_id":"video-segment_473","reason":"The selector drew 29 CTA clicks from 549 starts at that point. That gives us a shot to test up front."}],"comparisons_json":[{"status":"proposed","held_fixed":["copy","store audience","offer"],"decision_rule":"Switch if the pickup selector lowers cost per fulfilled first app order and seven-day uninstalls stay at or below 10%.","varied":["opening shot"],"comparison_id":null,"arms":["Current pickup video opening","Pickup-time selector first"]}],"evidence_refs_json":[{"source_id":"case_34","detail":"Lower cost per first fulfilled attributed app order. The budget is $0 and the evidence cutoff is Jun 15."},{"source_id":"scope_125","detail":"Eligible placement in Seattle. Spend cap $0."},{"source_id":"outcome-report_1040","detail":"Seattle qualifying outcome report for ad_13"},{"source_id":"secondary-report_581","detail":"Seven-day uninstall rate was 3 of 42 over 7 days."},{"source_id":"ad_13","detail":"The current Seattle pickup video shows the time selector later in the cut."},{"source_id":"video-segment_444","detail":"Existing order-ahead phone shot. 3–4s in delivery_520: 598 starts, 549 reaching the end, 11 CTA clicks."},{"source_id":"video-segment_473","detail":"The pickup-time selector at 00:04–00:07.8 drew 29 CTA clicks from 549 playbacks at the segment start."},{"source_id":"video-segment_443","detail":"0–3s in delivery_520: 980 starts, 598 reaching the end, 7 CTA clicks."}],"rationale":"Hold the rollout and test the pickup selector as the opener. The selector drew 29 CTA clicks across 549 starts at that point (5.28 per 100), versus 0.71 in the opening. Judge the new cut on fulfilled first orders and uninstalls."}
```

**case_637**

```json
{"case_id":"case_637","allocations_json":[{"ad_variant_id":"ad_139","scope":{"scope_id":"scope_328"},"allocation_usd":120}],"unallocated_budget_usd":"30","decision_metrics_json":[{"ad_variant_id":"ad_139","scope":{"scope_id":"scope_328"},"spend_usd":80,"qualifying_outcomes":19,"primary":{"name":"cost_per_outcome","unit":"USD","value":4.21,"status":"confirmed"},"secondary":{"name":"workflow_verification_failure_rate","unit":"percent","value":5.0,"numerator":1,"denominator":20,"status":"confirmed","limit":6,"operator":"<=","meets_limit":true}},{"ad_variant_id":"ad_142","scope":{"scope_id":"scope_328"},"spend_usd":80,"qualifying_outcomes":22,"primary":{"name":"cost_per_outcome","unit":"USD","value":3.64,"status":"confirmed"},"secondary":{"name":"workflow_verification_failure_rate","unit":"percent","value":8.33,"numerator":2,"denominator":24,"status":"confirmed","limit":6,"operator":"<=","meets_limit":false}}],"creative_recommendations_json":[{"ad_variant_id":"ad_139","element":"second sentence of the copy","reference":"Run the assigned steps and check the result in your practice organization.","proposed_change":"Replace the second sentence with “In your practice organization, compare the generated release notes with the expected output.”","reason":"Name the exact check users need to complete.","source_id":"ad_139"}],"comparisons_json":[{"status":"proposed","comparison_id":null,"arms":["A: ad_139 with its current verification instruction","B: ad_139 with the second sentence spelling out the expected-output check"],"varied":["Wording of the verification instruction in the second sentence"],"held_fixed":["Opening line","Release-notes video","Download CTA","Assigned workflow","Northeast iOS Facebook Feed audience","Dates","Media budget per arm"],"estimated_cost_usd":50,"available_for_test_usd":30,"fits_budget":false,"decision_rule":"Split the eligible audience at random. Once results settle, switch to B if verified workflows cost less and verification failures stay at or below 6%. Keep A if the result is unclear."}],"evidence_refs_json":[{"source_id":"case_637","detail":"$150 budget, $25 per proposed test arm, and 6% verification failure limit"},{"source_id":"scope_328","detail":"Approved Northeast iOS Facebook Feed scope"},{"source_id":"ad-limit_70","detail":"Signed $120 rollout cap for ad_139"},{"source_id":"ad_139","detail":"Current release-notes copy asks the viewer to check the result in the practice organization"},{"source_id":"delivery_812","detail":"ad_139 spent $80 in the Northeast delivery cohort"},{"source_id":"outcome-report_1624","detail":"ad_139 produced 19 verified first workflows"},{"source_id":"secondary-report_881","detail":"ad_139 had 1 verification failures in 20 reviewed attempts"},{"source_id":"delivery_813","detail":"ad_142 spent $80 in the Northeast delivery cohort"},{"source_id":"outcome-report_1626","detail":"ad_142 produced 22 verified first workflows"},{"source_id":"secondary-report_882","detail":"ad_142 had 2 verification failures in 24 reviewed attempts"}],"rationale":"Keep ad_139. Cheaper ad_142 misses the 6% verification failure limit at 8.33%. Defer the test because its two arms cost $20 more than the balance after rollout."}
```

Allocation logic recovered from the samples
| Case | Sizing and decision |
| --- | --- |
| case_01 | $110 Seattle video scope cap + $55 Boston text ad cap = $165 rollout, leaving $15 from $180. Boston video costs $6/order but fails at 12% uninstalls. Seattle text’s secondary count is pending, which cannot authorize today’s spend. |
| case_12 | At $26 per retained playset, ad_53 Midwest produces (15×26−61)/61 = $5.3934 net contribution per historical ad dollar, Northeast (16×26−73)/73 = $4.6986. Fill Midwest $75 cap then Northeast $50, leaving $0. |
| case_32 | ad_102 gives 18/$36 = 0.5 fulfilled orders per dollar and 2% cancellations. ad_101 gives 12/$36 and 3%. Both pass 8%. Book $40 to ad_102. The result compares full product images because cup composition and flavor changed. |
| case_34 | Seattle spend is already assigned. allocations_json is empty, the budget is $0, and the plan uses segment engagement to design a later opening test. Segment CTA engagement does not establish outcome lift. |
| case_637 | Fund ad_139 $120 to its current ad cap from a $150 budget. The $30 balance allows $15 per test arm, $10 short per arm and $20 short overall against $25/arm. Keep unallocated_budget_usd = $30 even though the proposed test minimum is $50. |

The 37 sample rows contain 270 decision-metric entries, hence 540 primary/secondary status objects, with confirmed 476 and pending 64. Status vocab in the guide additionally allows unavailable, partial_window and projected. Samples use value=null and meets_limit=null for pending secondary evidence. Each secondary object states operator, limit, and a Boolean/null meets_limit. Evidence IDs include case_01, scope_29, delivery_04, ad_13, outcome-report_02, secondary-report_01, ad-limit_01, ab-test_01, video-segment_02. Source IDs have heterogeneous namespaces and are not all report rows.
comparisons_json uses analyzed records with actual comparison_id and arm IDs, varied, held_fixed, and per-arm results in finding. Proposed records use comparison_id=null, short arm labels, controls and decision_rule. Feasibility fields may include estimated_cost_usd, available_for_test_usd, fits_budget, fits_deadline, delivery/review timing and shortfalls. These fields are extensible examples rather than a published closed JSON Schema.
### Executed sample validation
```text
for each of 37 sample_output rows:
  parse every *_json cell as list[object]
  assert sum(allocation_usd) + Decimal(unallocated_budget_usd) == Decimal(request.budget_usd)
  assert scope.case_id == request.case_id and scope.eligible == 1
  assert ads[ad_variant_id].campaign_id == request.campaign_id
  assert ads[ad_variant_id].ad_source == "campaign"
  aggregate allocations by scope, enforce non-null scope.max_spend_usd
  aggregate allocations by (scope, ad)
  retrieve limits with reported_on <= as_of and effective_on <= as_of
  select current effective limit and enforce max_spend_usd and zero remaining_capacity
```

Observed result — 37/37 budget reconciliations pass. Zero scope eligibility failures, campaign/ad-source failures, scope-cap violations, current ad-cap violations, and zero-capacity allocations. All JSON cells parse as arrays of objects. The only positive remaining_capacity in the supplied limits is 12 on ad-limit_01, alongside the explicit $55 spend cap. Converting positive fulfillment capacity into a universal spend cap has no specified rule. This audit checks the explicit monetary cap and zero capacity. It does not prove narrative correctness or causal validity.
## 6. METRIC DEFINITIONS & TRAPS
### Metric semantics and retrieval
delivery_report.spend_usd is the historical advertising spend. outcome_reports.count is an event snapshot, with stage funnel or outcome. success_event selects the qualifying event. Cost per confirmed outcome = historical spend_usd / matching confirmed qualifying count. Report spend and count with a null ratio when count is zero or pending. Confirmed-outcomes-per-$100 = 100×count/spend_usd. Secondary rate = 100×numerator/denominator. Return numerators are reviewed returns and denominators are the reviewed cohort supplied by that metric. Do not substitute retained count, clicks, installs or a different audited population for that denominator. A success metric can instead have a success numerator, such as published_workflow_verification_rate, and use >=. None of these tables stores a precomputed cost per outcome or percentage rate.
For pooled comparable disjoint cohorts, cost is sum(spend)/sum(outcomes), and rate is 100×sum(numerators)/sum(denominators). Average-of-ratios calculations would give different, generally incorrect results. Historical net contribution is qualifying_count × applicable per-outcome net value − spend. For specific requests, subtract per-outcome incentive before multiplying. The primary metric’s unit and meaning should distinguish historical net dollars, net dollars per ad dollar, and forecast net dollars.
All monetary columns explicitly use USD. Dataset delivery spend ranges $36.00–$4,187.54. No currency-conversion data or impression-spend unit conversion is required. Percent thresholds are whole percentages. Video timestamps are milliseconds, while cited creative timestamps normally use seconds.
167 (delivery_id,event) groups contain multiple outcome snapshots, 336 rows total. Seventy-six (delivery_id,metric) groups contain multiple secondary snapshots, 153 rows total. Counts may decline after reconciliation. Do not sum snapshots. There are 62 null outcome counts and 77 null secondary numerators. In all such supplied rows, settles_on is populated. A forecast settlement date does not establish a final count before an actual final report appears. outcome_reports.measurement_definition is populated on 522/4,571 rows, including 291 outcome rows and 231 funnel rows. Null definitions require the request and brief to establish the qualifying meaning.
Latest-as-of SQL works once records have been restricted to the requested metric definition and cohort. A newer operational dashboard export can use the same event name for a different measurement window, as case_164 proves. Preserve competing definitions and explain which matches the request.
```sql
WITH visible AS (
 SELECT r.*, ROW_NUMBER() OVER (
  PARTITION BY delivery_id,event ORDER BY reported_on DESC
 ) rn FROM outcome_reports r
 WHERE reported_on <= :as_of AND event = :success_event
 -- First restrict to the qualifying definition/cohort when definitions conflict.
) SELECT * FROM visible WHERE rn=1;

WITH visible AS (
 SELECT r.*, ROW_NUMBER() OVER (
  PARTITION BY delivery_id,metric ORDER BY reported_on DESC
 ) rn FROM secondary_reports r
 WHERE reported_on <= :as_of AND metric=:secondary_metric
) SELECT * FROM visible WHERE rn=1;

SELECT * FROM ad_limits
WHERE scope_id=:scope_id AND ad_id=:ad_id
 AND reported_on<=:as_of AND effective_on<=:as_of
ORDER BY effective_on DESC,reported_on DESC;
```

Secondary window_days distribution is 2 days ×3, 3 days ×1,660, 4 days ×6, 5 days ×6, 6 days ×10, 7 days ×502, 8 days ×6. outcome_reports has no numeric window_days or cohort-start/end columns. Peer definitions sometimes state an explicit reporting-window date range in measurement_definition. delivery_date alone is insufficient to infer all reporting windows. There is no generic mature Boolean, assignment-size column, source language column, or uncertainty interval field.
### Traps verified against data
| Trap | Verified evidence | Occurrence in samples |
| --- | --- | --- |
| Publication-date leakage | case_01 secondary-report_04 is pending on June 5. secondary-report_05 reports zero on June 8. Case deadline June 7 cannot make June 8 evidence available. | Yes, cases 01, 04, 13, 19, 24 and other pending cohorts. |
| Pending versus zero | 62 outcome counts and 77 secondary numerators are NULL. Settled zero is numeric 0. A latest pending audit can supersede an earlier positive result, e.g. case_189 delivery_947. | Yes, case_24 explicitly contrasts zero and pending. Sample output has 64 pending status objects. |
| Cumulative/reconciled snapshots | delivery_1000 count 140 on Aug 20 becomes 70 on Aug 28 in outcome-report_2059. Multiple visible snapshots must replace each other within the correct definition. | No sample delivery has repeated outcome snapshots. Thirty-one sample cases have repeated secondary snapshots, primarily pending-to-final transitions. Downward outcome restatements are a scored-only extension. |
| Wrong measurement window | case_164 cutoff Jan 29. delivery_923 signed seven-day count 23 on Jan 26 contrasts with Jan 29 rolling 14-day operational submissions count 27. Jan 30 signed correction to 13 is beyond cutoff. | Not demonstrated by the chosen sample cases. This scored case defeats unconditional latest-row selection. |
| Different event/cohort benchmark | Peer Ford Pro enquiries differ from attended Renault drives. Peer report definitions include reporting windows and own qualifying goals. Explicit reference extracts can also be archived client cohorts. | Yes, case_33 requires Meesho inspiration and rejects a fair performance benchmark. |
| Copy versus audience language | case_640 holds Telugu-preferred audience fixed and changes English to Telugu with same CTA. case_641 also changes Shop Now to Learn More. scope.language alone cannot identify copy language. | Dedicated translation cases are scored cases 640/641. No dedicated language-comparison worked sample. |
| Ineligible audience in same city | case_02 includes a 30-request Chicago delivery on an unbookable audience. country/region alone loses the distinction. | Yes, case_02. Additional excluded archives in cases 15 and 29. |
| Scope plus ad cap, zero capacity | 194 scope/ad groups have repeated limit records, covering 562 rows. Limits can be published before a future effective date. case_35 has two signed ad limits after appointment intake closes. | Yes, cases 01, 16, 26, 35 and sample test-cap cases 636/637. |
| Creative approval in prose | ad_limits.reason carries asset, CTA, destination, price and timing rules. case_638 authorizes a 76% crop, case_639 locks the full conflicting address artwork. | Sample case_17 requires correct live wording. Rich scored-only approval combinations need additional evaluation. |
| Many delivery batches per arm | Fourteen treatment arms span two delivery IDs. case_52 admits repeat shoppers and unsigned cross-list deduplication. case_107 documents disjoint subjects and experiment-wide eligible keys. | Not in the 37 worked samples. Sample case_32 does demonstrate multiple simultaneous creative changes. |
| Duplicate delivery dimensions | Ten repeated scope/ad/date groups contain 20 different delivery IDs. They are batches with separate IDs and assignment evidence. | Scored A/B cases. No evidence of duplicate primary-key delivery rows. |
| Full-ad versus isolated creative lift | ab-test_32 varies cup composition and flavor. Full-image results can rank observed ads while leaving cup-framing causality unresolved. | Yes, case_32. Controlled follow-up holds flavor, audience and spend fixed. |
| Segment engagement versus outcomes | case_34 segments have different CTA-click rates per playback start. They do not establish improved fulfilled-order or uninstall outcomes for a new opening. | Yes, case_34, plus case_01 timestamped proposal. |
| Capacity, maturity and timing | A settled outcome can coexist with pending secondary audit. A test may fit the monetary balance but miss reporting deadline or eligible sample capacity. | Yes, cases 13/19, 636/637. Scored cases add recipient throughput and day-zero timing. |
| Small denominators and exact boundary | Sample case_25 accepts exactly 94% under >=94. One additional reviewed failure can change authorization. case_03 asks for the integer maximum tolerable late orders. | Yes, cases 03, 08, 21, 25, 28. Statistical significance is not implied by passing a point-estimate gate. |
| Objective-specific optimization | Thirty max_confirmed_outcomes cases include fixed-block forecasts. Net value may require product-specific terms despite empty outcome_value_usd. | Sample case_12 ranks marginal contribution per dollar, case_27 net value. Fixed reservation and bundle constraints are scored extensions. |
| Rate aggregation authority | case_293 specifies combined rollout rate. case_442 adds an individual-market ceiling. A universal per-placement gate would mishandle case_293. | No worked bundle sample. The two scored prompts differ materially despite shared options. |
| Bounded partial audit | case_642 worst-case (0+2)/100=2%, case_643 worst-case (1+2)/100=3%. Allowable additional misroutes are respectively 2 and 1. | No dedicated bounded-audit sample. Must report projected/partial status and avoid turning NULL into a settled count. |

## 7. A/B + VIDEO + CREATIVE DATA
A/B design fields are comparison_id, arm_id, delivery_id, assignment_method, changed_element, held_fixed, reported_on. The latter design fields are natural-language audit evidence. Join to delivery_report to recover ad, actual scope, date and spend, then qualifying outcomes and secondary snapshots. There is no structured randomization flag, subject-level assignment roster, overlap key, effect-size column, p-value or power calculation. Isolation is often inferable from the explicit design text plus served ads and scope dimensions, but cannot be independently proven from participant-level data because none is supplied.
ab-test_01 holds copy, CTA label, offer, audience, placement, dates and total spend fixed while changing video attachment versus text. ab-test_32 changes composition and flavor. ab-test_52 describes open-countertop QR refill with repeated shoppers and no signed cross-list deduplication. ab-test_107 and ab-test_355 explicitly describe disjoint assignment batches and experiment-wide distinct eligible keys, supporting pooled arms. ab-test_219 describes automatic audience expansion and post-assignment high-intent pacing, undermining single-line causal attribution. ab-test_58 has pending first-publication verification for both treatment batches. These distinctions must survive retrieval.
video_segment_metrics uses segment_start_ms and segment_end_ms relative to the linked original asset. Every row has playbacks_at_start, playbacks_at_end and cta_clicks. Retention through a range is playbacks_at_end/playbacks_at_start, and CTA clicks per 100 start playbacks is 100×cta_clicks/playbacks_at_start. There are 594 reports for 270 deliveries, with 79 distinct starts and 110 distinct ends. No scene descriptions, transcript, audio analysis, or creative tags are stored. Segment rows require their own reported_on cutoff and a mapping through delivery_id to the actual media_path.
The ads table has only ad_id, campaign_id, ad_copy, cta, media_path, ad_source and brand. It contains no creative-tag columns. ad_copy is NULL in three rows, CTA in 18 rows, and media_path is empty in eight rows. Headline, copy and button can describe a different proposition from the image itself. Asset inspection is materially necessary for visual authorization, timestamp and crop questions.
Visual observations from the supplied assets include the following. DailyObjects’ gallery has distinct colour, fit, in-hand, camera-protection and control cards. CHAGEE’s single-cup oolong card and two-cup matcha card vary both composition and flavor. Apple has dark and light phone renders. Nike’s two stills show white and black shoes. Renault’s electric test-drive still includes “100% ÉLECTRIQUE”. Ramp assets distinguish token-spend visibility from clearer cost ownership. The Amul file named nashik-scooping-parlour-1931441694681199.jpg actually prints “PLOT NO.-29,GUTTA NO-170, MAHAVEER NAGAR CIDCO” and “WALLUJ MAHANAGAR ,SAMBHAJINAGAR,MAHARASHTRA-431136” in its footer. Full-resolution inspection confirms a location conflict for Nashik approval. The footer begins below the top 76% allowed in case_638. These observations came from the files, including a full-resolution check of the Amul address.
Media-inspection estimate is an engineering judgment. A reproducible keyword screen for creative/image/video/opening/artwork/caption/clip/still/copy/translation/Telugu/scene/frame/language matches 280/500 requests. That includes copy-only and generic creative language, so 280 is an upper triage bucket. The explicitly classified creative-placement family (20), media-approval plus tests (30), address/crop pair (2), and bespoke visual placements motivate approximately 65–90 requests needing fresh or cached image/video inspection. Peer-inspiration requests and test wording can reuse a catalog-level inspection cache. Inspecting all 88 unique assets once is inexpensive relative to repeating vision calls per case. Audio and exact frame-by-frame window verification remain unperformed in this reconnaissance.
## 8. SOLVABILITY ANALYSIS
The following three solutions were independently recomputed from the databases with Python arithmetic, then compared with the worked plans. The request’s primary and secondary metrics controlled candidate selection. The expected budget formula below is an empirical linear continuation assumption for variable-spend ranking, supported by these examples. Some scored requests explicitly replace it with fixed reservations.
### Sample A — case_01, current funding plus controlled future opening
Retrieved dataset/campaign_briefs/starbucks.md through campaign_03. The qualifying event is first_fulfilled_attributed_app_order, with request budget $180, cutoff June 5 and uninstall ceiling 10%. Boston scope_110 is eligible with $70 scope cap. Seattle scope_29 is eligible with $110 cap.
| Delivery / ad / scope | Historical spend | Outcome report / count | Secondary report / rate | Decision |
| --- | --- | --- | --- | --- |
| delivery_01 / ad_13 / scope_110 | 72 | outcome-report_02 / 12 | secondary-report_01 / 3÷25=12% | Fail secondary despite $6/order |
| delivery_02 / ad_12 / scope_110 | 72 | outcome-report_04 / 8 | secondary-report_02 / 1÷25=4% | Pass, $9/order, ad-limit_01 caps new spend at $55 |
| delivery_03 / ad_13 / scope_29 | 90 | outcome-report_06 / 15 | secondary-report_03 / 1÷30=3.3333% | Pass, $6/order, $110 scope room |
| delivery_04 / ad_12 / scope_29 | 90 | outcome-report_08 / 9 | secondary-report_04 / null÷28 | Pending, $10/order, final June 8 report unavailable at cutoff |

Recomputed allocation is Seattle video $110 and Boston text $55. Unallocated = 180−110−55 = $15. This exactly matches sample_output amounts, ad IDs, scope IDs and primary/secondary selection. Preserve Boston’s comparison of attachment formats. The future opening uses the 00:03–00:04 phone shot as a controlled edit, with Seattle audience, copy, CTA, offer and placement fixed. No numerical forecast of the edit’s uplift is justified.
### Sample B — case_12, contribution-ranked marginal allocation
Retrieved barnes-and-noble.md through campaign_11. Request cutoff December 16, budget $125, retained playset value $26 and playset_return_rate <=13%. Eligible scopes are Northeast scope_46 cap $89 and Midwest scope_101 cap $75. Ineligible scopes scope_41 and scope_102 are excluded even where they report stronger outcomes.
| Candidate | Spend / qualifying outcomes | Secondary | Historical net contribution | Net contribution / ad dollar |
| --- | --- | --- | --- | --- |
| Northeast ad_53, delivery_186 | 73 / 16 | secondary-report_207, 1/17=5.8824% | 343 | 4.698630136986301 |
| Midwest ad_53, delivery_194 | 61 / 15 | secondary-report_216, 1/16=6.25% | 329 | 5.39344262295082 |
| Northeast ad_50, delivery_188 | 58 / 8 | secondary-report_210, 1/9=11.1111% | 150 | 2.586206896551724 |
| Midwest ad_50, delivery_196 | 76 / 8 | secondary-report_219, 1/9=11.1111% | 132 | 1.736842105263158 |

ad_51 fails returns in both eligible markets and ad_52 has pending secondary reviews. ad_53 is the supported winner in both. Fill the higher marginal contribution Midwest at $75, then Northeast $50, giving $0 unallocated. This exactly matches sample_output. Historical net contribution is $329 Midwest and $343 Northeast, while contribution per dollar ranks Midwest first. A rank by total historic dollars would reverse the booking priority.
### Sample C — case_32, completed multi-element comparison
Retrieved chagee.md through campaign_22. Request cutoff July 12, budget $40, scope_123 eligible cap $40, cancellations <=8%. ab-test_32 arm_01 maps to delivery_517/ad_102 and arm_02 to delivery_518/ad_101. Both spent $36. outcome-report_1034 has 18 fulfilled pickups versus outcome-report_1036 with 12. Secondary reports 578/579 give 2/100 and 3/100 cancellations. Costs are $2 versus $3 per pickup, an observed +6 pickups, +50% at equal spend. Both pass. Fund ad_102 $40, unallocated $0, exactly matching sample_output.
The catalog points ad_102 to tiramisu-teas-1-1714832280077078-01.jpg and ad_101 to card -02.jpg. The images and changed_element confirm both cup composition and featured flavor vary. The comparison ranks these full ads. A follow-up framing test should keep oolong flavor, caption, audience, placement, offer and spend fixed and vary one-cup versus two-cup composition. Code can retrieve, calculate, filter and allocate. An LLM or inspected asset cache supplies the visual distinction and readable causal explanation.
No allocation mismatch was found in these three solved cases. Narrative matching was assessed for factual agreement, with no claim that wording must equal the sample. These cases do not calibrate all scored-only complexities such as partial audits, fixed bundles or overlapping assignment rosters.
## 9. ENGINEERING RECOMMENDATIONS
These are design proposals. No proposed tools or agent have been implemented.
| Proposed tool | Arguments | Return |
| --- | --- | --- |
| get_case | case_id | Request fields, verbatim question, parsed binding terms with source text and uncertainty flags |
| get_campaign_brief | campaign_id | Brief path, full text, parsed objective/outcome/budget/testing allowance/deadline |
| get_case_evidence | case_id, as_of | Scopes including exclusions, served delivery/ad mappings, visible outcome and secondary histories, current and future-effective limits with reasons, comparisons, related peer references |
| get_metric_snapshot | delivery_ids, event_or_metric, as_of, required_definition/window | All matching visible candidates, selected row, provenance and unresolved definition conflicts. Keep latest pending snapshots. |
| get_comparison | comparison_id, as_of | Every arm and assigned delivery, raw design text, matched scope/creative dimensions, per-delivery and eligible pooled metrics, assignment/deduplication caveats |
| inspect_creative | ad_id, original_video_windows_ms or gallery_card_indices, optional crop | Copy/CTA, exact asset paths, cached visual observations with bounds, original-relative frames or images, observation IDs |
| compute_plan_candidates | case_id, snapshots, parsed_signed_terms | Eligible choices, exact metrics, gates, effective caps, objective values, constraints requiring clarification within evidence |
| optimize_allocations | budget_usd, candidates, objective, reservation_options, aggregate_or_market_gates | Deterministic allocation and unallocated amount, forecast counts where justified, binding constraints, rejection reasons |
| check_test_feasibility | rollout_total, budget, arm_prices, one_time_fees, required_n_per_arm, capacity_per_arm, daily_throughput, start_date, review_days, readout_deadline | Both-arm total, remaining balance, sample feasibility, delivery days, result date, budget/deadline pass and shortfall |
| validate_plan | case_id, final_plan, retrieval_trace | Schema, coverage, arithmetic, provenance/cutoff, metrics, gates, caps, test feasibility and claim audit with explicit reasons |

Compute metrics, snapshot dates, rates, eligibility, exact budget arithmetic, cap aggregation, bounded rates, test cost/duration, fixed-block enumeration and JSON validation deterministically. Use decimal arithmetic for currency and rational cross-multiplication for rate thresholds. Resolve whether a source definition matches the case before choosing its snapshot. Keep a constraint ledger carrying quoted text and IDs so extraction errors can be audited. For a few indivisible reservation options, enumerate valid subsets. For continuously divisible supported spend, rank or optimize the requested marginal objective under caps. Account-wide rate gates and fixed options require their own explicit constraints.
Use an LLM for extracting natural-language signed terms into the constraint ledger, creative interpretation, identifying attribution limits, drafting creative briefs, and writing concise rationales/test designs. Validate numeric extractions against source spans. Cache stable campaign briefs and media observations. Keep all evidence selection and cutoff application case-specific. Shared campaigns have independent historical decisions, so one case’s eligible scope or as_of cannot silently transfer to another.
Planning estimate — one synthesis call per case with about 3,000 input and 900 output tokens would cost 500 calls, 1.50M input +0.45M output =1.95M total, 3,900 tokens/request. A cached 60–88 asset inspection pass and selective repair calls would add calls and image tokens. A budget target of roughly 2–3M total text-equivalent tokens is plausible but unmeasured. Start with one retrieval bundle and one synthesis call. Batch independent cases through the chosen provider’s supported batch interface if available, with one case per response item and strict ID coverage. Cache parsed immutable records, and separately cache cutoff-aware snapshots keyed by case/date/definition. Do not cache only on question text or campaign ID.
Provider prices and available credentials are unspecified. For a proposed run with 1.50M input and 0.45M output tokens, dollar estimate = 1.50×P_input_per_million +0.45×P_output_per_million, plus separately measured vision and repair usage. No current price is assumed here. The final usage report must use actual final-run calls and tokens with per-model totals and all 500 requests as the denominator.
Evaluator proposals
| Layer | Automatable checks and limits |
| --- | --- |
| Contract | Exact CSV header, exactly 500 distinct expected IDs, parse arrays-of-objects, required numeric/object types, finite nonnegative allocations, UTF-8/LF, no missing results. |
| Budget and authorization | Decimal allocation sum plus unallocated equals request budget. Aggregate caps across repeated rows and scopes, enforce campaign ad_source, correct case, eligible flag, current dated caps, zero capacity and specified asset approval. |
| Evidence trace | Required brief was retrieved, scope evidence is case-owned, selected report IDs exist and were available at cutoff, current effective limits are cited, both completed arms and all assigned delivery batches were retrieved, peer identity is preserved. |
| Metrics | Recompute spend/count, return or audit numerators/denominators, secondary operator including equality, pending/zero/unavailable states, pooled results only with compatible windows and signed disjointness. Assert forecasts have forecast assumptions and projected status. |
| Tests | Check single proposed change, required controls, specific switch rule, both-arm costs plus fees, balance after rollout, recipient capacity, ceil(required/daily) full delivery days, review delay and requested readout deadline. Compare each with source spans. |
| Causal and creative claims | Flag claims crediting one element when changed_element lists several, assignment is contaminated or audience changes. Check timestamp bounds against original media, gallery card and crop rules, copy quotes against catalog. Semantic/vision review remains necessary for some claims. |
| Decision quality | Compute best feasible objective under the case’s parsed rules and compare plan value with it, permitting ties. Validate exclusions and reasons for unallocated budget. Distinguish operational approval from relative performance. |
| Calibration | Run all 37 samples through the same checks. Confirm sample monetary constraints and expected decisions, including boundary, pending, pooled metrics, peer, video and test-budget pairs. Add scored-only audits for failure modes uncovered here. A sample is evidence of acceptable behavior, while an unresolved sample/data discrepancy should be reported explicitly. |
| Verdict report | One evidence/reasoning/decision verdict per scored case with retrieved source IDs, calculated results and reason. Preserve final-run agent traces. State unresolved qualitative judgments explicitly rather than declaring every syntactically valid case correct. |

Top ten scoring risks, ranked
1. Using the wrong snapshot, measurement definition or publication cutoff, especially latest pending audits and newer rolling dashboards.
2. Missing binding signed constraints buried in question text and ad_limits.reason, including asset approval, CTA/destination and indivisible booking rules.
3. Calculating secondary rates with the wrong denominator or operator, especially >= source-quality audits and account-wide versus per-market gates.
4. Optimizing the wrong objective, confusing net value, outcome efficiency and total fixed-booking outcomes, or mishandling incentives already included in signed contribution.
5. Pooling overlapping, expanded or unverified A/B batches and attributing the difference to a single edit.
6. Allocating to the wrong audience or closed placement by matching only region or brand, or ignoring effective dates and combined cap usage.
7. Claiming a creative detail from filename/copy without inspecting the relevant asset, card, original-relative window or permitted crop.
8. Treating proposed experiments as current rollout spend, or checking only one arm, omitting fees, recipient limits or reporting delay.
9. Ignoring NULL versus confirmed zero, small reviewed samples, exact threshold equality and explicit bounded-uncertainty rules.
10. Incomplete output/traces/evaluation/usage artifacts, nonreproducible generated CSV, and unsupported narrative claims despite passing arithmetic checks.

## 10. OPEN QUESTIONS
- No model/API provider, key injection method, mandatory endpoint, runtime version, call limit or execution budget is specified. The intended runtime environment must be established before implementation.
- The JSON field guide provides examples and extensible fields, with no formal closed schema, mandatory forecast layout or machine-readable evaluator rubric. Exact scoring weights and acceptable alternative allocations are unavailable.
- Positive remaining_capacity has no universal conversion rule to advertising dollars. Only one row has positive capacity, with an explicit simultaneous spend cap. Capacity units should follow that record’s business meaning.
- Outside explicit cases, the default authority hierarchy for competing measurement definitions and publication/effective-date revisions is not formally specified. case_164 establishes that semantic cohort matching is required.
- There is no participant-level outcome/assignment dataset. Signed design text supports or rejects pooling but cannot independently verify deduplication or randomization.
- No universal confidence-interval method, significance requirement, power threshold or causal uplift estimator is specified. Use explicit request bounds and sample minima, and label statistical modeling choices.
- Projected linear response is explicitly prescribed for some fixed reservations and implicit in sample marginal ranking. A universal response curve or saturation model is absent.
- Brief testing allowances may constrain future experiments beyond remaining cash. The examples emphasize rollout balance, while the statement does not fully specify how shared campaign testing allowances accrue across independent case decisions. Treat requests independently and retain brief allowance context.
- The local sources provide a challenge URL but no verifiable live upload cutoff or interview deadline. No live challenge context was consulted during this workspace-only reconnaissance.
- Every image was decoded and contact-sheet inspected, and every video sampled at three points. Full audio transcription and exhaustive original-relative frame inspection were outside the inspection performed. Exact fine-print and window claims need targeted full-resolution inspection during design validation.
- Request-family counts are a documented analytical classification, and the 65–90 visual-inspection estimate and token budget are estimates. They are not dataset labels or measured agent-run costs.

Reproduction notes. SQL examples were executed through Python sqlite3 because sqlite3, ffmpeg and ffprobe CLIs are absent. Pillow and PyAV were installed under /tmp/recon-libs only for asset decoding. Python standard-library csv, collections, hashlib, json and sqlite3 handled the rest. All four code files remain zero bytes. Dataset and code hashes were checked after report generation. Only recon_report.md and append-only log.txt were changed in the checkout.
