# Agent v1 acceptance

The approved live run used `gpt-5.4-mini-2026-03-17` on the sample repository exported from `5c2fdf27d1a1f45cda8c420a4a0f445ce79e9bfa`. All three turns share snapshot `72eb0fd2df43f2a84d9c59da53e41b664f9d9c8590ed5e010723444f36703581`. The user authorized up to 18 requests, USD 0.44, zero retries and zero judge calls for these three questions.

| Task | Actual result | API calls | Estimated USD |
| --- | --- | ---: | ---: |
| Explain calculate_checksum | First structured-only adapter received a response it could not decode into a decision. No tool executed. The raw decision text was not retained by that revision. | 1 | 0.00068925 |
| Follow up about its test | Native search found candidates. The first read requested lines outside the symbol. The model corrected the range to lines 4–5 and cited the assertion on 294. | 4 | 0.00455100 |
| Locate KafkaConsumer configuration | Native search returned no matches. The model stopped with insufficient_context. | 2 | 0.00213600 |
| Total | 7,327 input and 418 output tokens | 7 | 0.00737625 |

The first turn used the M3 structured decision adapter. The last two used the newly added native function-call adapter. The follow-up inherited the previous question despite the failed answer. The first question was not retried. Request IDs, durations, tool arguments/results, cited ranges and provider-reported usage are in the [first](live/f01.agent.json), [second](live/f02.agent.json) and [third](live/f03.agent.json) turn archives. Costs use frozen uncached rates of USD 0.75/M input and 4.50/M output. Billing reconciliation is outside this report. [Model pricing](https://developers.openai.com/api/docs/models/gpt-5.4-mini)

The recorded follow-up matches the source assertion. This assessment was made by the development agent. No independent human or LLM judge scored the tasks. The empty search supports abstention and cannot prove universal absence. One real run on a small fixture does not establish general model accuracy or an advantage over single-turn QA.

The [development comparison](development.json) includes the three saved live turns. The other thirteen Agent decisions used the offline fixture. All sixteen single-turn QA rows used real retrieval with answer generation disabled. Token and latency fields retain their recorded scopes. The eight reserved tasks have no published run here. See the [replay and evaluation commands](../../docs/agent-v1.md).
