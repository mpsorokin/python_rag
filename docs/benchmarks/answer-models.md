# Answer models

**Decision.** The current default is `MiniMax-M3.1-Flash` with medium effort for all roles. The historical comparison below used low effort for Flash. See the [v1 evaluation](../evaluation-report.md) for the reasoning comparison. It replaced `MiniMax-M4` on 2027-01-02. All four candidates passed all 20 questions, so this dataset gives no quality reason against it. It is too small and too easy to prove that the models are equal.

## Results

One run on 2027-01-01 with an M Plan key, at 20 requests per minute across all models.

| Model | Correct | Invalid citations | TTFT median / max, s | Total median, s | USD per 1,000 answers |
|---|---:|---:|---:|---:|---:|
| MiniMax-M4, effort=low | 20/20 | 0 | 0.95 / 2.17 | 1.25 | 0.500 |
| MiniMax-M3.1-Flash, effort=low | 20/20 | 0 | 1.25 / 2.55 | 1.38 | 0.086 |
| DeepSeek-Flash, effort=none | 20/20 | 0 | 1.08 / 1.39 | 1.28 | 0.109 |
| MiniMax-M3, effort=none | 20/20 | 0 | 0.50 / 2.43 | 0.78 | 0.154 |

A later run of `MiniMax-M4` alone also required the answer to be in the language of the question. It passed 20/20 with a TTFT of 1.29 s median and 3.30 s maximum, at $0.336 per 1,000 answers. Latency and cache hits vary between runs, so small differences in the table are noise.

An earlier run stopped at the rate limit of the key. In it, `MiniMax-M4` gave one correct number but cited a neighboring passage that does not contain it. The API cannot detect this, because it only checks that the cited passage was in the context.

## Method

- At the time, the [mini dataset](../../datasets/eval/mini/questions.jsonl) had 20 questions, `m01` to `m20`: 16 with an answer and 4 without, in Russian and English, over eight fictional documents. One document contains an injected instruction.
- Each question comes with five passages in a fixed shuffled order: the evidence and distractors, taken from the same document first. Retrieval therefore has no influence on the result.
- An answer is correct if it contains the expected facts and cites a passage that holds the evidence. Questions without an answer must be refused. The check is a text match, not a judge model.
- TTFT is the time to the first visible text, after any reasoning. It excludes retrieval. Each model handles one request at a time.
- Contexts are short, from 351 to 741 estimated tokens against a budget of 8,000. Real requests will be slower and cost more.
- Cost uses list prices, including cache reads. `DeepSeek-Flash` is charged at its peak price.

## Limits of an M Plan key

About 45 requests within 20 seconds led to error 2062, well below the documented 200 requests per minute. At 20 requests per minute there were no rejections.

## Run the benchmark today

The [script](../../benchmarks/llm_models.py) reads the current mini corpus and question file, which have grown since the 20-question measurement. The first command uses the current default effort. Explicit model names select the historical candidate settings. These commands start new measurements and may produce different results.

```bash
uv run python -m benchmarks.llm_models --rpm 20  # Configured answer model only
# Explicit comparison of the four original candidates
uv run python -m benchmarks.llm_models MiniMax-M4 MiniMax-M3.1-Flash DeepSeek-Flash MiniMax-M3 --rpm 20
```

The requests are billed or count against the plan quota of every listed model.
