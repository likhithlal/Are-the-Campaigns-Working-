# Final scored run API usage

The scored run completed 500 of 500 requests.

Provider: OpenAI Responses API. Model: `gpt-5.4-mini-2026-03-17`. Reasoning effort: none; service tier: default.
Usage and settled cost come from the project wallet. Cached input is included in input tokens. Unknown response usage is not imputed.
Pricing provenance: https://developers.openai.com/api/docs/models/gpt-5.4-mini . Configured USD per million tokens: input 0.75, cached input 0.075, output 4.50.

| Scope | Calls | Known usage | Input | Cached input | Output | Settled USD |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| historical | 3 | 3 | 32708 | 9984 | 10080 | 0.06315180 |
| scored-full-run | 1358 | 1357 | 6430184 | 261376 | 254735 | 5.79251670 |
| semantic-v5-continuation | 10 | 10 | 54618 | 9600 | 2816 | 0.04715550 |
| semantic-v5-operand-fix | 6 | 6 | 38155 | 0 | 1623 | 0.03591975 |
| semantic-v5-remaining-repair | 1 | 1 | 4955 | 0 | 161 | 0.00444075 |

Reported scored tokens total 6,684,919, averaging 13,369.84 per request (12,860.37 input and 509.47 output).
All project scopes together recorded 1,378 attempts and 6,830,035 known tokens.
New scored-run calls: 1358; settled spending: USD 5.79251670.
Scored-run per-request average across the 500 scored IDs: 2.716 calls, USD 0.01158503 settled cost.
Cumulative settled project spending: USD 5.94318450.
Conservative outstanding reservation: USD 0.30460800.
Available within USD 20 ceiling after settled spend and holds: USD 13.75220750.
Historical smoke and saved-response reuse are shown separately above; reused responses are not new calls.
Coding-assistant usage is separate and is not represented in this API wallet.

## Unsettled attempts

- case_43 / recommendation_synthesis: reserved; full reservation USD 0.304608 remains counted conservatively.
