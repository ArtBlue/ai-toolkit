# SubQ Savant 1.4: long-context test and head-to-head (December 2026)

[SubQ](https://docs.subq.ai/) sells an OpenAI-compatible API whose model, Savant 1.4 (`subq-savant-1.4`, Preview), reads up to 4M tokens in one request and always reasons before answering. Prices at the time: $0.10 per 1M input tokens, $0.01 cached, $0.50 per 1M output, reasoning billed as output. A second model, Snap 1.3, answers yes/no, choice and score questions only, at `POST /v1/systemone`.

`subq_test.py` is the smoke and long-context test (standard library only, key in `$SUBQ_API_KEY`):

```bash
python3 subq_test.py                                  # all tests, haystacks of 100K and 1M tokens
python3 subq_test.py --sizes 100000,1000000,3500000   # near the 4M window, about $0.90
```

## What it showed

1. **Basics all work:** chat, streaming, function calling, JSON-schema output, and Snap's typed decisions (0.25 s).
2. **Retrieval holds to 3.5M tokens.** Three codes hidden at 10%, 50% and 90% depth were found at 77K, 770K and 3.5M tokens. 3.5M took 60 to 99 seconds and $0.35 a request.
3. **Answers vary between runs.** Temperature is fixed at 1. Summing 20 figures scattered through about 1M tokens was right 6 times out of 7; one run said 271 where the answer was 284, on the same document. For an exact answer, ask twice and compare.
4. **Thinking effort is unpredictable at scale.** On 0.5M to 1.9M token inputs, a run sometimes spent its whole output allowance (60K to 150K tokens) reasoning and returned nothing. Which effort level failed changed from job to job.
5. **Rate limit:** two requests over about 2.5M tokens inside one minute hit the 5M input-tokens-per-minute limit (429, not charged).

## Head-to-head on real work

The corpus was a private markdown knowledge base of operating rules and procedures for AI agents. Every claim from every run was pooled, shuffled and judged blind by a separate Claude Opus 5.5 agent with access to the files.

**Finding contradictions between rule files, one request, no tools, about 555K tokens:**

| Model | Real problems | False claims | Time | Cost at list price, one request, no caching |
|---|---|---|---|---|
| SubQ Savant 1.4, high effort | 12 | 0 | 9 min | $0.11 |
| Claude Haiku 5.5 | 14 | 7 | 4 min | $0.55 |
| Claude Sonnet 5.5, high effort | 26 | 4 | 7 min | $2.28 |
| Claude Sonnet 5.5, no thinking | 2 | 33 | 71 s | $1.71 |

**Checking whether ~1,500 journal entries were actually carried into the files they named, about 1.9M tokens:** SubQ returned nothing in two runs ($0.43). A Claude Opus 5.5 agent that searched the files with tools found 5, all real, in 5 minutes.

On this evidence SubQ's reasoning sits around Claude Haiku 5.5: fewer findings than Sonnet with thinking, very few false ones, the lowest cost per real finding, and the only option of the three that reads past 1M tokens in one request. It is weakest on judging hundreds of separate items, where an agent that can search and confirm does better than one read of everything.
