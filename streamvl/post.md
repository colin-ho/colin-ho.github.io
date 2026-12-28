Computer use is moving from screenshots to live video. This month OpenAI launched [Skydive](https://openai.com/index/meet-skydive/), their new dedicated computer use application, which streams the whole desktop to the model in real time. OpenAI says Skydive reacts 17× faster. {#motivation}

Robotics is another emerging use case for real time video, and it is making real progress. OpenAI tested [GPT-Ada](https://openai.com/index/voyager/) on 50 robot tasks, including sorting blocks on a moving conveyor belt, and benchmarks like [Embodied Playground](https://arxiv.org/abs/2610.27039) test whether an agent can revise its plan as it sees the results of its actions. The tasks are also getting longer. By Physical Intelligence’s own measure, its new model [π1](https://www.pi.website/blog/pi1) gets halfway, on average, through tasks that take an expert teleoperator almost seven minutes, up from 39 seconds for its model eight months earlier.

Computer use agents and robots both need low latency visuals on the current scene and access to context from minutes earlier. I wanted to see how far an off-the-shelf vision-language model (VLM), Qwen3.5-4B, could get on both without fine-tuning.

**TL;DR**

- **Low latency: cache the visual embeddings and language model state incrementally.** For a 60 second live video stream, incremental caching cut median time to first token (TTFT) from 673 to 40 ms, without any measurable difference to accuracy.
- **Long context: retain the full history, and drop up to 44% of the visual tokens to cover more video.** On questions about something shown 25 minutes earlier in the same video, the model scored 69.0% with the full history, against 39.5% with only the latest minute. But a live stream fills the native 262,144-token context window in about 19 minutes. Dropping visual tokens extends that to about 33 minutes, for a loss of about 1.5 points of accuracy on shorter videos and no measurable loss on the 25-minute questions.

## The task {#task}

Video frames arrive continuously. A question can arrive at any point, and the model has to answer from the frames it’s seen up to then. Some questions are about the current scene, and others are about something that happened minutes earlier. The scene keeps changing, so a slow answer can be out of date when it arrives.

![The model can only use frames from before the question. Not to scale.](charts/task.svg)

Performance is measured by TTFT, by end-to-end latency, which is the time to the complete answer, and by accuracy on multiple-choice benchmarks.

## Results at a glance {#results}

I tested two optimizations: caching, for low latency, and token reduction, for long context. Neither changes the model’s weights or architecture.

### Low latency: caching {#results-caching}

Qwen3.5-4B turns video into visual embeddings, then prefills them into a language model state. With the question placed after the video, neither depends on the question, so both can be computed as frames arrive and cached. The baseline caches nothing: every question preprocesses, encodes and prefills the entire video.

| One minute of video                               | TTFT      | Speedup | Complete answer | Speedup  |
|---------------------------------------------------|-----------|---------|-----------------|----------|
| Baseline, no caching                              | 673 ms    | 1×      | 1,026 ms        | 1×       |
| Visual embeddings cached                          | 418 ms    | 1.6×    | 772 ms          | 1.3×     |
| Visual embeddings and language model state cached | **40 ms** | **17×** | **390 ms**      | **2.6×** |

Note: Median of 12 requests on one H100.

Caching moves that work ahead of the question. It costs [about 70 ms per second of video](#cost), whether or not a question arrives, and the KV cache grows by [about 430 MiB per minute](#memory).

### Long context: token reduction {#results-long}

To answer about earlier events, the model has to retain them and still be able to use them. In one [LVBench](https://huggingface.co/datasets/zai-org/LVBench) video, a burger is made three minutes in. Twenty-five minutes later, the model is asked which vegetables were in it. Over 280 questions like that one, where each frame pair is one second of video:

| What the model keeps                         | Accuracy  |
|----------------------------------------------|-----------|
| Full history                                 | **69.0%** |
| 60 frame pairs, spread evenly over the video | 57.8%     |
| 60 frame pairs, the latest minute            | 39.5%     |
| No video, question only                      | 30.0%     |

Note: The full history can go past the native 262,144-token context window, so these runs raised the limit.

The full history has a cost: on a separate set of questions about recent video, it scored [5.2 points below the latest minute](#long).

So answering about the past needs far more than a minute of video, but the KV cache and the context window limit how much can be retained. Consecutive frames repeat much of the same information, so some of their visual tokens can be dropped. {#results-tokens}

| Visual tokens per frame pair | Native context window lasts | Accuracy |
|------------------------------|-----------------------------|----------|
| 220, every token             | 19 min                      | 77.3%    |
| 124, 44% dropped at random   | **33 min**                  | 75.9%    |

Note: 1,151 questions from [StreamingBench and OVO-Bench](#data), with at most 16.6 minutes of video. How long the window lasts is projected from the tokens per pair.

On the questions asked 25 minutes later, dropping 44% made no measurable difference to accuracy. On a live stream, it saved [almost no time](#live). I also compared it with [lower frame rates and resolutions](#compression).

#### An example with 44% fewer tokens {#demo}

Here’s random dropping on a five-second NBA clip. Qwen gives the same answer with 124 visual tokens per frame pair as it does with all 220.

![The blank squares are the tokens that were dropped. Unlike this demo, the benchmark runs keep every token in the first pair.](blocks/demo.html)

> What type of shot did the player in purple attempt? Answer in one short sentence.

![Answers with 220 and 124 tokens per pair](blocks/answers.html)

## Experimental setup {#setup}

### Data {#data}

All the questions are multiple choice, and the model only gets sampled frames, with no audio or subtitles.

- **Long history:** [LVBench](https://huggingface.co/datasets/zai-org/LVBench) has videos of at least 30 minutes, such as TV shows, sports broadcasts and vlogs. It records when the answer to each question is on screen, so each question can be asked right then, and again 25 minutes later. I used 280 questions over 92 videos for this, and another 193 questions, over 78 videos, about recent video. The best token reduction technique is tested on the same questions.
- **Caching and token reduction:** 1,151 questions over 398 shorter videos from [StreamingBench](https://github.com/THUNLP-MT/StreamingBench) and [OVO-Bench](https://github.com/JoeLeelyf/OVO-Bench), enough to measure a difference of one or two points. The longest history is 16.6 minutes.

Some answers can be inferred from the question and choices alone, so the long-history results include a score with no video. Random guessing would score 25%. The appendix has [example questions](#examples) and explains [the scoring](#scoring).

### Model and video

The model is [Qwen3.5-4B](https://huggingface.co/Qwen/Qwen3.5-4B), a vision encoder followed by a hybrid language model. Of its [32 language model layers](https://huggingface.co/Qwen/Qwen3.5-4B/blob/main/config.json), eight use full attention with a KV cache, and the other 24 use Gated DeltaNet with [a fixed-size recurrent state](#deltanet).

Video is sampled at two frames per second and resized to 640 × 352. The encoder takes frames in pairs, called temporal groups, so there’s one group per second. Each one becomes a 20 × 11 grid, or 220 visual tokens.

![The count on the right is the running total of visual tokens to prefill, excluding timestamps and prompt text.](charts/tokens.svg)

The model weights are in BF16. Unless noted otherwise, the latency measurements are single-stream runs on one NVIDIA H100 80 GB.

### The baseline {#baseline}

A live stream decodes and resizes each frame once, as it arrives, so timing starts after that. For every question, the baseline preprocesses all of the sampled frames, runs the vision encoder on them, and prefills the language model with the entire video and question.

The baseline runs in PyTorch with Hugging Face Transformers. It isn’t the default stock setup: I added the [Flash Linear Attention](https://github.com/fla-org/flash-linear-attention) (FLA) kernels for the Gated DeltaNet layers. That’s a simple optimization, and it made median TTFT with a minute of video 1.6× faster, from 1,079 to 673 ms, so I used it as the baseline.

![Where the baseline’s 673 ms goes, with 60 seconds of video. LM is the language model.](charts/baseline.svg)

LM prefill and the vision encoder take 84% of the time, and both process the same video again for every question.

Unless noted otherwise, the latency tests use three OVO-Bench clips and this prompt: “Describe what is happening in the latest frames in one short sentence.”

## Low latency: caching {#execution}

The history of a live stream grows every second, and the baseline processes all of it for every question, so its TTFT grows too. It goes from 79 ms with 5 seconds of video to 673 ms with 60.

Most of that work is repeated, because the only new input is the video that has arrived since the last question. Caching the visual embeddings and the language model state means each frame pair is processed once, as it arrives.

### Caching visual embeddings {#vision}

Qwen’s separation of vision encoder and language model, in addition to the fact that temporal groups are encoded independently without cross-group attention, makes the visual embeddings an easy candidate for caching.

![Each frame pair is encoded once, as it arrives. The language model still prefills all of them for every question.](charts/embeddings.svg)

I’d expected the encoder to attend across the entire video to pick up motion, but the [encoder](https://github.com/huggingface/transformers/blob/main/src/transformers/models/qwen3_5/modeling_qwen3_5.py) leaves that to the language model.

Caching the visual embeddings brought median TTFT down to 418 ms, 1.6× faster than the baseline. Preprocessing and vision encoding now run as frames arrive, and nearly all of what remains is LM prefill.

### Caching the language model state {#incremental}

The language model is causal, so its state can be cached too, and extended with each new frame pair. This is prefix caching, which serving systems like [vLLM](https://docs.vllm.ai/en/latest/design/prefix_caching.html) and [SGLang](https://arxiv.org/abs/2312.07104) use to share prompts between requests. Here the prefix grows every second, and the recurrent part of the state can’t be rolled back after a question.

#### Branching the state for each question

Prefilling a question and generating its answer also append to the KV cache and overwrite the recurrent state. Without undoing that, the next answer would be conditioned on the previous question and answer too.

![Q2 can use the entire video so far without seeing Q1 or its answer.](charts/branching.svg)

The KV cache can be truncated back to its earlier length. DeltaNet overwrites its state in place, which leaves nothing to truncate, so it has to be copied before the question and restored afterward. That copy is 49.5 MiB [however long the video gets](#deltanet), and TTFT includes the time to make it.

#### Latency over the first minute

![Each point is the median of 12 requests after a warm-up, four per clip. [Download the medians](latency.csv).](charts/latency.svg)

With the language model state cached, prefill only covers the question, so TTFT stayed flat. With no caching, or with only the visual embeddings cached, every question still prefills the entire history.

With both caches, the model scored 77.27% on the 1,151 questions, against 77.16% for the baseline. The 95% interval for the difference runs from −0.15 to +0.37 points, so caching made no measurable difference to accuracy. {#cache-accuracy}

#### End-to-end latency {#end-to-end}

TTFT only covers the first token. Does the saving carry over to the complete answer?

It does. With a minute of video, the median complete answer takes 1,026 ms with no caching, 772 ms with only the visual embeddings cached, and 390 ms with both cached, 2.6× faster than the baseline.

The speedup is smaller than for TTFT because caching doesn’t change how fast the rest of the answer is generated. Each later token takes about 23 ms in all three setups, or about 350 ms for a 16-token answer.

Note: (Side note: while implementing this, I ran into [a 400 ms stall](#attention) in cuDNN, the attention backend PyTorch had picked, when decoding one token at a time. Switching those steps to FlashAttention fixed it.)

### The cost of maintaining a live stream {#cost}

The ingestion cost is the time it takes to preprocess, encode and prefill each second of video as it arrives. Decoding it takes the CPU about 13 ms more. A pair is processed once both of its frames have arrived, so the newest frame in the state can be about a second old. If a second of video takes longer than a second to ingest, the system falls behind.

| Mean ingestion cost per video second | Visual embeddings cached | + language model state cached |
|--------------------------------------|--------------------------|-------------------|
| First minute · three clips           | 15.4 ms                  | 69.9 ms           |
| Ten minutes · one longer clip        | 17.5 ms                  | 76.8 ms           |

Caching the language model state costs about 55 ms more per second of video than caching only the embeddings. With a minute of history, each question then skips about 380 ms of prefill, so total compute breaks even at a question every seven seconds or so. I’d cache both even if questions come less often, because the extra work finishes before the question arrives and doesn’t add to TTFT.

At about 70 ms per second of video, one stream takes up about 7% of an H100’s time. With a minute of history and a question every 15 seconds on each stream, the slower of two H100 machines kept up with [4 streams and the faster one with 10](#streams).

Memory is the other limit. At 18 minutes, one stream takes 7.58 GiB for the KV cache and about 1.1 GiB for the cached embeddings, so I estimate that an 80 GB H100 could hold seven or eight streams.

Generating an answer holds up ingestion too, unless new frames are [ingested between output tokens](#scheduling).

## Long context: token reduction {#long-context}

Caching makes the full history available for every question, but it also makes the state grow with the stream. This section tests whether the model needs all of that history, then how to make it take fewer tokens.

### Retaining the full history {#long}

If a small part of the video were enough to answer from, the KV cache would stay bounded. To test that, the full history is compared with states built from 60 frame pairs, which is a minute of video or about 13,800 tokens. The pairs are either the latest minute, spread evenly over the whole video, or half of each, and they keep their original timestamps.

Each of the 280 questions has its answer in the first seven minutes, and is asked twice: as soon as the answer has been shown, and again after 25 more minutes of video. Another 193 questions test recent video after a long history. Each is asked as soon as its answer has been shown, 25 to 45 minutes in.

| What the model keeps                | Early video, asked right away | Early video, asked 25 minutes later | Recent video, asked right away |
|-------------------------------------|------------------|------------------------|--------------|
| Full history                        | 77.2%            | 69.0%                  | 66.3%        |
| 60 pairs, spread evenly             | 75.0%            | 57.8%                  | 54.0%        |
| 60 pairs, the latest minute         | 77.4%            | 39.5%                  | 71.5%        |
| 60 pairs, half latest, half spread  | 77.1%            | 53.5%                  | 70.9%        |
| No video, question only             | 30.0%            | 30.0%                  | 25.5%        |

Note: Differences are computed before rounding, with 95% intervals for the full history. Asked 25 minutes later: 11.3 points above the spread pairs (7.3 to 15.2), 29.5 above the latest minute (23.5 to 35.8) and 8.2 below its own score right away (4.4 to 11.8). On recent video: 5.2 below the latest minute (1.9 to 8.4).

**Dropping old video only hurts once the question is about old video.** When the question comes right after the answer was shown, every set of 60 pairs is within about two points of the full history. Twenty-five minutes later, the latest minute no longer includes that moment, and the spread pairs include it for only 126 of the 280 questions.

**Accuracy on early events drops even with the full history.** Nothing was removed from it, but the model answered fewer questions correctly after 25 more minutes of video.

**More history can hurt.** On recent video, the latest minute alone beat the full history. Going past the native context window [doesn’t explain all of that](#recent-loss).

**Mixing recent and spread pairs doesn’t get the best of both.** The mix matched the latest minute on recent video, but it was still far behind the full history 25 minutes later.

The smaller states also have to be prefilled again for every question: an even sample changes as the video gets longer, and old frames can’t be removed from the latest minute in place. For 60 pairs with cached embeddings, TTFT is about 10× slower, at 418 ms instead of 40.

If every question is about recent video, the latest minute is more accurate and keeps the KV cache bounded, at that higher TTFT. If some are about earlier events, I’d retain the full history.

Other systems select what to keep. [ReKV](https://arxiv.org/abs/2503.00540) stores the KV cache of past video and loads back the parts relevant to each question, though that wouldn’t cover Qwen’s recurrent state. [StreamingVLM](https://arxiv.org/abs/2510.09608) keeps a short window of recent visual tokens and a longer one of text.

### The memory and context it takes {#memory}

The cached embeddings take up 64.5 MiB per minute of video. The recurrent state stays at 49.5 MiB, but the KV cache keeps growing. A second of video is about 230 tokens: 220 visual tokens, plus the timestamp and formatting. At [32 KiB per token](#kv), that’s about 430 MiB of KV cache per minute.

The context window fills up as well. After ten minutes, the stream had used 52.6% of the model’s native 262,144 tokens, and at that rate the window is full after about 19 minutes. Qwen says the window [can be extended](https://huggingface.co/Qwen/Qwen3.5-4B) to about a million tokens.

![Blue is visual tokens, orange is timestamps and formatting, and the striped region is projected from the ten-minute rate.](charts/memory.svg)

Old video can’t be removed from the state in place, because it has already influenced later keys and values, and the recurrent state. Rebuilding the state from a later point took about 5 seconds for five minutes of cached embeddings on a separate machine with an RTX 5090.

Extending the window doesn’t make the KV cache any smaller. To retain more video in the same memory, each second of it has to take fewer tokens.

### Reducing visual tokens {#compression}

Visual tokens are most of what fills the KV cache and the context window. Since consecutive frames repeat much of the same information, the language model may not need all 220 from every pair. In 12 short clips, tokens at the same position in consecutive pairs had a mean cosine similarity of 0.955 in static scenes, 0.808 with a moving camera and 0.633 across hard cuts.

There are three ways to reduce the number of visual tokens:

- **Sample at a lower frame rate.**
- **Encode at a lower resolution.**
- **Drop tokens after the vision encoder,** at random or by cosine similarity.

I compared all three on the shorter videos, then tested the best one over a longer history.

#### Comparing the techniques {#techniques}

| Technique                        | Tokens removed | Accuracy  | Change in points (95% interval) | Native context window lasts |
|----------------------------------|----------------|-----------|---------------------------------|---------------|
| Every token, 2 fps               | 0%             | 77.3%     | —                               | 19 min        |
| Drop tokens at random            | 25%            | 76.3%     | −1.1 (−1.8 to −0.4)             | 25 min        |
| **Drop tokens at random**        | **44%**        | **75.9%** | **−1.5 (−2.2 to −0.8)**         | **33 min**    |
| [Drop tokens by cosine similarity](#dropping) | 44%            | 76.1%     | −1.2 (−2.0 to −0.4)             | —             |
| Lower resolution, 480×256        | 45%            | 74.9%     | −2.5 (−3.5 to −1.5)             | 34 min        |
| 1 fps                            | 50%            | 72.8%     | −4.6 (−6.0 to −3.2)             | 38 min        |
| 1 fps, plus the newest pair      | 50%            | 75.9%     | −1.4 (−2.5 to −0.4)             | 38 min        |
| 0.5 fps, plus the newest pair    | 75%            | 74.4%     | −2.9 (−4.3 to −1.6)             | 76 min        |

Note: 1,151 questions over 398 videos. “Plus the newest pair” adds the newest frame pair when a question arrives, so the current scene is always included. The 44% random row is the mean of three random seeds. How long the window lasts is projected from the tokens per pair. Similarity drops a different number from each pair, so its row has no window length. Changes are computed before rounding.

**If tokens have to go, I’d drop 44% at random.** One fps plus the newest pair matches its accuracy and removes more tokens, but that pair is processed after the question arrives, which made [TTFT 2.3× slower](#fps-latency). Nothing else that removes as many tokens is measurably more accurate, and a fixed number of tokens per pair makes it predictable how long the context window lasts.

Of [six drop rates](#budgets) from 25% to 95%, 44% is the largest with a loss under two points, the most I wanted to accept. The loss was larger, 4.2 points, on [spatial understanding](#kinds) questions.

**Choosing tokens by similarity didn’t help.** [Dropping by cosine similarity](#dropping) keeps the tokens that changed, so I expected it to beat random dropping, but the difference was too small to measure.

**Most of the loss at 1 fps comes from missing the newest frames.** Adding the newest pair back recovers about three of the 4.6 points.

The appendix has [more frame rates](#fps) and [results on held-out videos](#heldout).

#### Dropping 44% over a long history {#long-dropping}

The shorter videos have at most 16.6 minutes of history. To see whether dropping 44% holds up over more, I ran it on the [long-history questions](#long).

| Full history          | Early video, asked right away | Early video, asked 25 minutes later | Recent video, asked right away |
|-----------------------|-------|-------|-------|
| Every token           | 77.2% | 69.0% | 66.3% |
| 44% dropped at random | 77.0% | 69.3% | 67.0% |

Note: The longest history was 621,439 tokens, or 362,815 with 44% dropped.

Dropping 44% holds up: none of the differences is large enough to measure.

On a live stream, dropping tokens saves memory and context, not time. After [18 minutes](#live), the KV cache was 1.7× smaller, at 4.42 GiB instead of 7.58, but each frame pair took about as long to process. If KV cache memory allows it, I’d extend the context window and keep every token. Otherwise, I’d drop 44%.

## Limitations {#limits}

- **One model.** All of these results are from Qwen3.5-4B. Other models may use a long history better or worse.
- **Narrow video domain.** The long-history test covers a few kinds of video, mostly TV shows, cartoons, sports and vlogs. It doesn’t include robot cameras or screen recordings, so the results may not carry over to them.
- **One short prompt.** Most latency measurements use the same one-sentence prompt. A longer question takes longer to prefill, so its TTFT would be higher.
- **Brief changes on screen.** At two frames per second, the model can miss anything that’s visible for less than half a second, so accuracy on fast events could be lower.

## Conclusion {#conclusion}

I wanted to see how far an off-the-shelf VLM could get on low latency and long context without fine-tuning. With a minute of video, Qwen3.5-4B starts answering in about 40 ms, and it can still answer questions about something shown 25 minutes earlier.

**For low latency, cache the visual embeddings and language model state incrementally.** With a minute of video, that made TTFT 17× faster and the [complete answer](#end-to-end) 2.6× faster than with no caching.

**For long context, retain the full history, and drop up to 44% of the visual tokens to cover more video.** On questions asked 25 minutes later, the full history scored 29.5 points above the latest minute. Dropping tokens stretches the native context window from about 19 minutes of video to 33, for about 1.5 points of accuracy on shorter videos.

Thirty-three minutes is still short for an agent that runs all day. Next, I want to try a learned codec: a small model trained to pick the tokens that the language model needs to answer questions.

The code and latency recordings are on [GitHub](https://github.com/colin-ho/streamvl).

## Appendix {#appendix}

### Example questions {#examples}

**LVBench.** The vegetables go into the burger by 3:07. The question is asked at 28:08, when they’re no longer on screen:

![Burger question](blocks/lvbench-later.html)

With no video, the model still picks the right answer in three of the four [orderings of the choices](#scoring).

The second example is about recent video, so it’s asked as soon as the answer has been shown. With no video, the model never gets it right:

![Questions and stills from [LVBench](https://huggingface.co/datasets/zai-org/LVBench), with spelling corrected. Source videos: [burger](https://www.youtube.com/watch?v=O14bbpvy2x0) and [food street](https://www.youtube.com/watch?v=wgBlACG927Y).](blocks/lvbench-recent.html)

**OVO-Bench.** Some questions only need the current scene, such as these two about small text.

![Two questions about the current scene](blocks/current-scene.html)

Other questions ask about an earlier event. In this kitchen clip, you can still see the slices in the bowl when the question arrives, so a correct answer alone doesn’t show whether it came from the earlier frames or just the last one.

![Questions and stills from [OVO-Bench](https://huggingface.co/datasets/JoeLeelyf/OVO-Bench), items 1419, 1364 and 1. The kitchen example comes from [Ego4D](https://ego4d-data.org/). Answer choices omitted here.](blocks/earlier-event.html)

### Scoring multiple-choice answers {#scoring}

A model can lean toward one letter, such as A, whatever the question is. To cancel that out, each question was asked several times with the choices rotated, so each choice appeared once under every letter.

The model’s highest-probability letter counted as its answer each time. If it was right in three of four orderings, the question scored 0.75. The accuracy is the average over all questions.

The baseline encoded the video and prefilled the whole history again for every question, and the orderings of a question shared that one prefill. To check that sharing didn’t matter, the first ordering of 258 questions was also run as a completely separate request. The model picked the same choice in 257 of them.

Across all orderings, the baseline and the cached runs disagreed on 59 of 4,543 answers. In 32 of the 59, the baseline’s top two choices were exactly tied.

### Dropping tokens by cosine similarity {#dropping}

This borrows from video codecs like H.264, which mostly store what changed between full frames. Here, a visual token is sent to the language model only when it has changed.

For each position in the 20 × 11 grid, a new token is compared with the last one sent. If their cosine similarity is above 0.80, the new token is dropped. This removed about 44% of the tokens. The rest keep their original position IDs, so the model still knows where and when each one belongs.

[TimeChat-Online](https://arxiv.org/abs/2504.17343) and [ViCoStream](https://arxiv.org/abs/2606.19849) use similar methods.

It scored 76.1%. A separate random run, matched to drop the same number from each pair, scored 75.7%. The 95% interval for the difference runs from −0.3 to +1.2 points, so this doesn’t show that similarity is better.

### The full history on recent video {#recent-loss}

On the recent-video questions, the full history goes past the native context window, which could explain some of its 5.2-point loss. It doesn’t explain all of it: on the 78 questions where dropping 44% of the tokens kept the history inside the window, that history still scored 6.7 points below the latest minute (95% interval 1.7 to 11.6).

### Accuracy by question type {#kinds}

| Questions                 | Count | Every token | 44% dropped at random | 1 fps + newest pair |
|---------------------------|-------|-------------|-----------------------|---------------------|
| Current scene             | 748   | 81.5%       | −1.7 (−2.6 to −0.9)   | −1.0 (−2.1 to +0.2) |
| Earlier event             | 403   | 69.7%       | −1.0 (−2.2 to +0.1)   | −2.3 (−4.2 to −0.3) |
| Reading text              | 196   | 88.5%       | −2.0 (−3.8 to −0.1)   | −0.3 (−2.4 to +1.9) |
| Spatial understanding     | 122   | 63.9%       | −4.2 (−6.9 to −1.6)   | −1.8 (−4.7 to +2.0) |
| Over 5 minutes of history | 294   | 74.1%       | −1.7 (−2.8 to −0.6)   | −0.9 (−2.7 to +0.8) |

Note: The last two columns are changes in points against every token, with 95% intervals. Random dropping is the mean of three seeds. The rows overlap, and I chose them after seeing the overall result, so they’re exploratory. Spatial understanding had the largest loss of any question type with at least 50 questions.

### Dropping tokens on held-out videos {#heldout}

The main results come from the videos used to develop these methods, so the 25% and 44% drop rates were also run on held-out ones.

| Technique                       | Accuracy | Change in points (95% interval) |
|---------------------------------|----------|---------------------------------|
| Every token                     | 77.66%   | —                               |
| Drop 25% at random, three seeds | 77.01%   | −0.64 (−1.55 to +0.23)          |
| Drop 44% at random, one seed    | 77.15%   | −0.50 (−1.85 to +0.86)          |

Note: 298 questions over 94 videos.

The losses were smaller here, but each interval includes both zero and the loss on the main question set.

### Frame rates from 0.25 to 8 fps {#fps}

On a 110-question pilot, going above 2 fps moved accuracy by about a point in either direction, for 2 to 4× the tokens.

| Frame rate            | Visual tokens per second | Accuracy, 110 questions | Accuracy, 1,151 questions |
|-----------------------|--------------------------|-------------------------|---------------------------|
| No video              | 0                        | 51.4%                   | 41.4%                     |
| 0.25 fps              | 27.5                     | 68.9%                   | —                         |
| 0.5 fps               | 55                       | 82.0%                   | 67.5%                     |
| 0.5 fps + newest pair | 55                       | 84.5%                   | 74.4%                     |
| 1 fps                 | 110                      | 82.5%                   | 72.8%                     |
| 1 fps + newest pair   | 110                      | —                       | 75.9%                     |
| **2 fps**             | 220                      | 85.5%                   | **77.3%**                 |
| 4 fps                 | 440                      | 86.6%                   | —                         |
| 8 fps                 | 880                      | 84.5%                   | —                         |

Note: The pilot used 40 other StreamingBench videos. “No video” is the score from the question and choices alone. The newest pair adds about 230 tokens per question, which are removed after the answer.

On a live stream, 1 fps plus the newest pair halves the ingestion cost but more than doubles TTFT: {#fps-latency}

| One stream, 18 minutes in   | Ingestion per video second | TTFT  |
|-----------------------------|----------------------------|-------|
| 2 fps, every token          | 55 ms                      | 42 ms |
| 1 fps, plus the newest pair | 27 ms                      | 95 ms |

Note: Median of three passes over one OVO-Bench video on one H100, fed as fast as the model could take it.

Ingestion took about 70 ms per second of video in the [cost measurements](#cost), which ran on a slower H100 machine. [Two machines](#streams) can differ by 1.6×.

### Token dropping on a live stream {#live}

On recorded video, dropping tokens speeds up prefill, because [several pairs can be prefilled in one call](#batching). On a live stream, pairs arrive one per second, so there’s nothing to batch. To see whether dropping tokens still saves time, 18 minutes of video went through the model one pair at a time.

| Tokens per pair   | Time per pair, first minute | Time per pair, last minute | KV cache in use | Context window used |
|-------------------|-----------------------------|----------------------------|-----------------|---------------------|
| 220 · every token | 48.5 ms                     | 54.8 ms                    | 7.58 GiB        | 95%                 |
| 165 · 25% dropped | 47.9 ms                     | 55.5 ms                    | 5.77 GiB        | 72%                 |
| 124 · 44% dropped | 49.0 ms                     | 52.4 ms                    | 4.42 GiB        | 55%                 |

Note: One OVO-Bench video on an H100, fed as fast as the model could take it. Times are the mean of two runs and cover the language model only. Memory and context are at 18 minutes.

Most of the time per pair is overhead that doesn’t depend on how many tokens are in it. Each pair launches about 2,240 separate GPU operations, and the GPU spends most of the time waiting for the CPU to launch the next one. A profile with ten minutes of video cached shows the split:

| Tokens per pair   | GPU computing | GPU idle | Total   |
|-------------------|---------------|----------|---------|
| 220 · every token | 25.9 ms       | 48.3 ms  | 74.2 ms |
| 124 · 44% dropped | 16.8 ms       | 57.9 ms  | 74.6 ms |

Note: Mean of two runs on one H100, on a slower machine than the table above. Totals were timed without the profiler.

With 44% of the tokens dropped, the GPU’s computing was 1.5× faster, but the total didn’t move. A runtime with less overhead per call, such as one that compiles the model into fewer operations, could turn that into a real saving.

### Stream capacity of one GPU {#streams}

At about 70 ms of work per second of video, one H100 should have time for about 14 streams. To test that, I ran up to 14 one-minute streams at once in real time, without questions and then with one per stream every 15 seconds.

The two H100 machines I got from Modal took 57 and 92 ms per frame pair. The difference is probably the CPU: in a later profile of two other machines, one about 1.5× slower than the other, the GPU’s computing time was the same, and the slower one spent longer [waiting for the CPU](#live).

| H100 machine | Time per pair | Streams, no questions | Streams, with questions |
|--------------|---------------|-----------------------|-------------------------|
| Faster       | 57 ms         | 14, the most tried    | 10                      |
| Slower       | 92 ms         | 10                    | 4                       |

Note: The most streams that kept up, out of 1, 2, 4, 8, 10, 12 and 14. Keeping up means every pair in the last 15 seconds was processed within a second of arriving. Answers were capped at 16 tokens. Attention used FlashAttention, which avoids [a stall in cuDNN](#attention).

Questions lower stream capacity because nothing is batched: while the GPU answers for one stream, new pairs from all of them wait.

### Attention and DeltaNet state {#deltanet}

**Full attention** appends each new key and value to its layer’s KV cache. A query can read from individual entries all the way back to the first token. Each of the eight full attention layers stores a key and a value for every token, split over four heads of 256 two-byte numbers: {#kv}

8 layers × 2 × 4 heads × 256 × 2 bytes = 32 KiB per token {.center}

**Gated DeltaNet** keeps a 128 × 128 matrix *S* in each of its heads. The matrix acts like a mapping from keys to values that the model continually corrects.

Starting with a zero matrix, the model uses the incoming key to look up the value it would currently predict. It compares that prediction with the actual incoming value and writes a correction based on the difference. Learned gates control how much of the previous state survives and how strongly to apply the correction.

The query then reads from the updated matrix.

Each of the 24 DeltaNet layers has 32 heads, and the matrices are 32-bit floats:

24 layers × 32 heads × 128 × 128 × 4 bytes = 48 MiB {.center}

Each layer also has a short convolution that keeps its last few inputs, which adds 1.5 MiB.

![Schematic of one head. The matrix on the right changes with every token but occupies the same amount of memory.](charts/deltanet.svg)

### A 400 ms attention stall {#attention}

One answer started in 55 ms but took **8.2 seconds** to finish, at about 400 ms per token. Rerunning the same prompt took about half a second.

The profiler showed that PyTorch had picked cuDNN as the attention backend. To isolate it, I replayed a single-token attention call at eight KV cache lengths, twice each:

| Single attention call | New length | Repeat   |
|-----------------------|------------|----------|
| Automatic             | 387 ms     | 0.091 ms |
| Forced cuDNN          | 389 ms     | 0.099 ms |
| Forced FlashAttention | 0.089 ms   | 0.088 ms |

Note: Medians over the eight lengths.

The slow call happens the first time cuDNN sees a KV cache length. Every new token makes the cache one entry longer, so every token can pay for it. Selecting FlashAttention for single-token decode avoids the stall.

### Scheduling ingestion alongside generation {#scheduling}

Generation and ingestion share the language model state, so a long answer makes new frame pairs wait. “Finish first” completes the answer before ingesting new pairs. “Interleave” ingests them between output tokens: it saves the answer branch, advances the video state and resumes the answer from its original prefix.

| One replay per policy   | Finish first | Interleave |
|-------------------------|--------------|------------|
| Median TTFT             | 59.6 ms      | 59.7 ms    |
| Max pair delay          | 2,201 ms     | 142 ms     |
| Max age of latest frame | 3.20 s       | 1.14 s     |
| Max gap between tokens  | 43 ms        | 130 ms     |

Note: After ten minutes of history, one frame pair arrived per second for 45 seconds, with nine questions 4.3 seconds apart. TTFT includes queueing. Pair delay runs from both frames being available to the end of their ingestion. All nine answers matched.

Interleaving doesn’t stop questions from waiting for each other. With answers capped at 240 tokens instead of 64, questions waited for seconds under both policies. Under interleaving, five of them saw frames up to four seconds newer than the question. {#stress}

To answer only from the frames that had arrived by the time of the question, the state would have to be saved when the question arrives, before ingesting more.

### Token budgets and prefill on recorded video {#batching}

On recorded video, several frame pairs can be prefilled in one call. Each call was filled up to about 3,520 visual tokens, which is 16 pairs with every token and 29 with 44% dropped. Fewer calls made prefill 1.94× faster at 44%.

Tokens are dropped after the vision encoder, so decoding and encoding cost the same, and the whole pipeline is an estimated 1.14× faster.

| Kept after first pair | Accuracy | Prefill speedup | Est. pipeline speedup |
| --------------------- | -------- | ------------ | ------------------ |
| 220 · every token     | 77.35%   | 1.00×        | 1.00×              |
| 165 · 25% dropped     | 76.25%   | 1.46×        | 1.10×              |
| 124 · 44% dropped     | 75.90%   | 1.94×        | 1.14×              |
| 88 · 60% dropped      | 74.41%   | 2.83×        | 1.22×              |
| 55 · 75% dropped      | 72.83%   | 4.24×        | 1.26×              |
| 22 · 90% dropped      | 68.85%   | 6.96×        | 1.31×              |
| 11 · 95% dropped      | 64.14%   | 8.53×        | 1.32×              |
{.compare}

Note: Random dropping with one seed, 1,151 questions. [Download the measurements](curve.csv). Prefill was batched differently from the caching runs, so the run with every token scored 77.35% here instead of 77.27%. The pipeline speedup also counts the measured cost of decoding, vision encoding and answering.

![The bars are pointwise 95% intervals from 20,000 paired bootstrap samples of whole videos, with one random seed. The dashed line marks a two-point loss.](charts/budgets.svg) {#budgets}
