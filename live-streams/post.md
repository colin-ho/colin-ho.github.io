In [an earlier post](https://colin-ho.github.io/streamvl/), I modified Qwen3.5-4B's inference code to support real-time question answering on live video. The model receives video at two frames per second. Every second, the new frames are encoded into visual tokens, 44% of those are dropped at random, and the language model prefills the rest into its KV caches and recurrent states. {#motivation}

Questions can arrive at any time. At that point, the only work left is to prefill the question, which produces the first token, and decode the rest of the answer. With a single stream and a minute of video, the median time to first token (TTFT) was 40 ms.

However, one H100 could only serve **9 live streams** that way. Median TTFT was also higher, at **76 ms**: about 46 to prefill the question, and 30 spent waiting for the GPU to finish work for the other streams.

In this post, I set out to serve as many streams as possible without making answers slower.

**TL;DR**

Two things limited the number of streams: launch overhead, which is the time the GPU spends waiting for the CPU to launch its kernels, and the size of the KV caches. After two quick wins, FlashAttention 3 and GPU preprocessing, I had Claude implement five optimizations:

- **Less launch overhead:** CUDA graphs for the video, and new fused CUDA kernels for the questions.
- **Less KV cache memory:** CUDA virtual memory, and an 8-bit KV cache.
- **Less GPU time per second of video:** batching across streams.

With the quick wins, they took one H100 from **9 live streams to 40**. Median TTFT went from **76 to 29 ms**, and the median 16-token answer from **495 to 176 ms**, with no measurable change in accuracy.

## The task {#the-task}

One H100 answers questions about many live streams at once. Each stream sends video at two frames per second, and every second, the new frames are encoded and prefilled. Questions can arrive at any time. In the test, every stream gets one every 15 seconds.

The streams are between 0 and 18 minutes old, spread evenly, so the GPU always holds a mix of short and long histories.

![Half a minute of the task. A sketch, with frames from two of the streams.](charts/task.svg)

The goal is to fit as many streams as possible, under two conditions:

- The video keeps up. Every second of it is processed within a second of arriving.
- Answers don't get slower. TTFT and the time for the full answer, both median and p95, stay within 10 ms of the slowest run of the earlier post's code. [The appendix](#how-streams-were-counted) has the exact limits.

## Results {#results}

I added the changes one at a time and counted the streams after each one. Each row with a + includes the ones above it:

| Change | Streams | GPU cost per stream-hour | Median TTFT | Median answer | Accuracy |
|---|---:|---:|---:|---:|---:|
| The earlier post's code | 9 | $0.48 | 76 ms | 495 ms | 75.8% |
| + FlashAttention 3 | 9 | $0.48 | 67 ms | 494 ms | 75.9% |
| + GPU preprocessing | 10 | $0.43 | 56 ms | 474 ms | same |
| + CUDA graphs | 19 | $0.23 | 49 ms | 184 ms | same |
| + Virtual memory | 26 | $0.17 | 48 ms | 185 ms | same |
| + 8-bit KV cache | 31 | $0.14 | 53 ms | 214 ms | 75.7% |
| + Fused kernels | 36 | $0.12 | 24 ms | 173 ms | 76.0% |
| + Batching across streams | 40 | $0.11 | 29 ms | 176 ms | 75.8% |
{.wide}

Note: An H100 costs $4.29 an hour on Modal. CPUs, memory and video decoding are extra. An answer is 16 tokens. Accuracy is on 1,151 multiple-choice questions, described in [the setup](#data). Rows marked “same” left the model's state bit for bit identical to the row above.

![Live streams one H100 kept up with after each step.](charts/ladder.svg)

In the speed test, every question is “What is happening in the latest frames? Answer in one short sentence.” Here it's asked 13 minutes into the video on the left, and 4 minutes into the one on the right:

![The newest frame when each question was asked. Both videos are from [LVBench](https://huggingface.co/datasets/zai-org/LVBench). Sources: [left](https://www.youtube.com/watch?v=evYm0cELO3I), [right](https://www.youtube.com/watch?v=O14bbpvy2x0).](blocks/example.html)

| | Left | Right |
|---|:---|:---|
| The earlier post's code | The chef is grilling the tamales on a barbecue. | The person is holding a plate with food on it. |
| The final version | The chef is grilling the tamales on a barbecue. | The person is holding a plate with a sandwich and fries on it. |

Over a minute with 9 streams, both versions answered the same 33 questions, and 26 of the answers are word for word the same. The other seven describe the same scene differently, like the one on the right.

## Experimental setup {#experimental-setup}

### Model {#model}

The model is Qwen3.5-4B in BF16. Its vision encoder turns each second of video, two frames at 640 × 352, into 220 visual tokens, and 124 are left after dropping.

Of its 32 language model layers, eight use full attention, with a KV cache that grows with the video. The other 24 use Gated DeltaNet, a form of linear attention with a recurrent state that has a fixed size ([how it works](#gated-deltanet)).

### Data {#data}

- **Speed:** each stream plays a different video from LVBench, which has long videos such as TV shows, sports broadcasts and vlogs.
- **Accuracy:** the same 1,151 multiple-choice questions as in the earlier post, over 398 videos from StreamingBench and OVO-Bench. That's enough to measure a difference of half a point. But half of them are asked within the first three minutes of a video, and the streams here are up to 18 minutes old.
- **Accuracy with a long history:** 280 questions over 92 LVBench videos, all with the answer shown in the first seven minutes. Each is asked 10 minutes after that, with 10 to 17 minutes of history. They're here because the error of an 8-bit KV cache grows with the history.

### Hardware {#hardware}

Every measurement in the main text is from one NVIDIA H100 80 GB. GPU memory is sold in units of 2<sup>30</sup> bytes, and this one reports 85 billion bytes, so memory use below is out of 85 GB.

## Diagnosis {#diagnosis}

I first profiled the earlier post's code, to see where the GPU's time and memory were going.

Each stream adds a second of video every second, and a question every 15. Once all of that takes more than one second of GPU time per second, work arrives faster than it's processed, and the queue keeps growing.

The KV caches of all the streams also have to fit in GPU memory. So the number of streams is limited by either GPU time or GPU memory. Close to the GPU time limit, questions also wait longer, so latency can go over its limit first.

With the earlier post's code, it was GPU time. At 9 streams, processing video took 690 ms of every second (69%) and answering questions took 260 ms (26%). That's 950 ms in total, and a tenth stream would have needed about 105 more. Only 47 of the 85 GB of memory were in use (55%).

Here, GPU time means the time the GPU is occupied with a second of video or a question, so nothing else can start. It isn't running kernels for all of it.

### Where the time goes {#where-the-time-goes}

I ran the same test for another minute, with a timer on every part. A second of video took 74 ms in this run, and 77 in [the main one](#every-step-in-detail). The vision encoder and its preprocessing were 24 of them, and the language model was the other 50. But the GPU only ran kernels for 16 of those 50 (33%):

![One second of video with the earlier post's code, averaged over a minute with 9 streams.](charts/second.svg)

It spends the rest waiting for the CPU, which launches the language model's 2,200 or so kernels one by one. It starts one about every 22 µs, but each only runs for about 7. So the GPU waits after almost every one:

![Half a millisecond in the Gated DeltaNet layers, from a trace. The profiler slows down the CPU, so the gaps are a little longer here than without it.](charts/gaps.svg)

Most of those kernels are in the 24 Gated DeltaNet layers, because Transformers builds each one out of 68 small GPU operations, MLP included. Answers have the same problem, only worse: the CPU launches about as many kernels for each decode step, which is a single token, as it does for a whole second of video.

### Where the memory goes {#where-the-memory-goes}

Every token of history takes 32 KiB in the KV caches, so an 18-minute stream needs 4.7 GB. It usually takes more, because each cache is a buffer that doubles in size when it fills up:

![The KV cache buffers of the 9 streams, from youngest to oldest.](charts/buffers.svg)

With 9 GB of weights, that leaves room for 19 or 20 streams. GPU time limits the earlier post's code long before that, but for anything much faster, the limit is memory. So it moves between the two, and each step below targets whichever it is at that point:

![The GPU's time and memory in use after each step, at the most streams it kept up with. Time is out of every second, for video and answers together. Memory is out of 85 GB.](charts/limits.svg)

## Low-hanging fruit {#low-hanging-fruit}

**FlashAttention 3.** The earlier post used FlashAttention 2. Version 3 is a rewrite for the H100's generation of GPUs. For a second of video, the attention layers run 1.6× faster with 16,000 tokens of history, and 2.9× with 138,000. [The appendix](#flashattention-3) explains why.

**GPU preprocessing.** The CPU was normalizing the frames and cutting them into patches, on the same thread that launches the kernels. That now runs on the GPU, and a timer that made the CPU wait for the GPU is gone.

**Result:** together, the two took the H100 from 9 to 10 streams. A second of video went from 77 to 58 ms. GPU time is still the limit.

## The five optimizations {#the-five-optimizations}

### 1. Launch with CUDA graphs {#1-launch-with-cuda-graphs}

Most of the kernels for a second of video are the same every time, in the same order and on tensors of the same shapes. So their launches can be captured once, as [CUDA graphs](https://pytorch.org/blog/accelerating-pytorch-with-cuda-graphs/).

<blockquote class="explain">
<p><strong>Why CUDA graphs exist</strong></p>
<p>Normally, the CPU launches every kernel separately. Each time, Python and PyTorch work out the shapes, allocate the output and set up the arguments, and then the CUDA driver submits the kernel. That takes about as long for a 5 µs kernel as for a 5 ms one.</p>
<p>When the same code runs again with the same shapes and memory addresses, all of that CPU work has the same result. A CUDA graph does it once. After that, replaying the graph launches all of its kernels with one call.</p>
<p>The limitation is that the shapes and memory addresses are fixed, so every input size needs a graph of its own.</p>
</blockquote>

#### Which layers are captured {#which-layers-are-captured}

Qwen's language model has 32 layers: 24 Gated DeltaNet and 8 full attention. Only the Gated DeltaNet layers are in CUDA graphs. The difference is how each kind stores the history:

- The Gated DeltaNet layers are captured. Their history is a recurrent state, which has the same size however long the video gets. Every second, they run on tensors of the same shapes.
- The full attention layers aren't captured. Their history is K and V, which get about 133 rows longer every second. So each second would need a new graph. Padding them to a fixed length would avoid that, but then every second would cost as much as the longest history.

Because the layers come in groups of three Gated DeltaNet and then one full attention, the Gated DeltaNet layers can be captured in sets of three. That's why one pass through the language model uses 8 graphs:

![The language model's 32 layers, in order. Each box is one CUDA graph.](charts/graph-layers.svg)

#### How many graphs that takes {#how-many-graphs-that-takes}

A graph only fits one number of tokens, so the 8 graphs are captured again for every number that comes up. A second of video is 132 to 135 tokens, depending on how long its timestamp is in text. When decoding an answer, each step is a single token.

| Input | Tokens | CUDA graphs |
|---|---|---|
| A second of video | 132, 133, 134 or 135 | 4 × 8 = 32 |
| A decode step | 1 | 8 |
| Two frames, in the vision encoder | always the same size | 1 |
| Total | | 41 |

All 41 are captured once, at startup. A question can have any number of tokens, so its prefill is still launched normally.

#### How streams share them {#how-streams-share-them}

The memory addresses in a graph are fixed too, so the graphs always read and write the recurrent state in the same place. Each stream has its own state, so it's copied there before the stream is processed, and copied back when the next second or answer is another stream's:

![All streams use the same graphs, one at a time. Here, stream 2 is being processed.](charts/shared-state.svg)

**Result:** 10 to 19 streams. A second of video went from 58 to 18 ms, and the median answer from 474 to 184 ms. With one more stream, the GPU ran out of memory.

### 2. Allocate the KV caches with virtual memory {#2-allocate-the-kv-caches-with-virtual-memory}

At 19 streams, the KV cache buffers take 68 GB, and 20 of those are empty. PyTorch allocates a buffer's memory all at once, so the only way to grow one is to allocate a bigger one and copy the KV cache over. Doubling keeps those copies rare, but leaves up to half the buffer empty.

Instead, the KV cache can use CUDA's [virtual memory API](https://developer.nvidia.com/blog/introducing-low-level-gpu-virtual-memory-management/):

1. When a stream starts, it reserves virtual addresses for the whole context window up front (`cuMemAddressReserve`). That uses no GPU memory.
2. As the history grows, it maps physical memory into the next part of that range, 2 MiB at a time (`cuMemMap`).

The addresses never change, so nothing is copied. And there's no half-empty buffer, because memory is only added when it's needed:

![How each kind of buffer grows when it's full. A sketch.](charts/growth.svg)

**Result:** 19 to 26 streams. Memory is still the limit, but now about 67 of the GPU's 85 GB are KV caches (79%), and almost none of that is empty.

### 3. Store the KV cache in 8 bits {#3-store-the-kv-cache-in-8-bits}

The only way to fit more is to store less per token. FlashAttention 3 can read keys and values as 8-bit floats (FP8) instead of BF16, which halves the KV cache. FP8 covers a much smaller range, so the values are [scaled](#fp8-scales) before they're stored.

The problem is that it gets less accurate as the history grows. With the default settings, the attention output is off by 3.2% at 16,000 tokens of history, and by 13.5% at 137,000.

vLLM [saw the same](https://vllm.ai/blog/2026-04-22-fp8-kvcache) and changed the kernel. The cause is that the H100 loses precision when one FP8 matrix multiplication adds up many products, so over a long history, small terms are lost to rounding.

Most of that can be avoided with a setting, `num_splits`, that [splits K and V](#flashattention-3) by position between more thread blocks. Each split adds up its own part, and FlashAttention combines the parts [in FP32](https://github.com/Dao-AILab/flash-attention/blob/main/hopper/flash_api.cpp). With 64 splits, no FP8 matrix multiplication covers more than about 2,100 tokens, and the error stays under 3%:

![Relative error of the attention output against FP32, for one second of video over all eight attention layers. All but the BF16 line are FP8.](charts/precision.svg)

That was enough to keep the accuracy: it scored 75.7% on the 1,151 questions, against 75.9% before. On [the 280 with a long history](#accuracy-with-a-long-history), it scored 73.7%, against 73.6%. Neither change is large enough to tell apart from zero.

FP8 also costs time. Converting the new queries, keys and values adds a few small launches to every attention layer, so each decode step takes 10.7 ms instead of 9.0.

**Result:** 26 to 31 streams. The median answer went from 185 to 214 ms. GPU time is the limit again, instead of memory.

### 4. Fuse the Gated DeltaNet kernels {#4-fuse-the-gated-deltanet-kernels}

Much of the launch overhead that's left is in the first token of each answer, where the question is prefilled. A question can be any length, so it doesn't fit a graph. With the earlier post's code, that takes 49 ms, and the GPU only runs kernels for about 10 of them.

Without a graph, the overhead can still be cut by launching fewer kernels. Most of them are in the Gated DeltaNet layers, so those get new, fused kernels.

The core of a Gated DeltaNet layer is a recurrence: it goes through the tokens in order, and each one updates the recurrent state. Before it, matrix multiplications and a convolution prepare the queries, keys, values and gates. After it come a norm, a gate, another matrix multiplication and the MLP.

Transformers launches 68 kernels for all of that. Eight are matrix multiplications, and eight are for the recurrence, which comes from [flash-linear-attention](https://github.com/fla-org/flash-linear-attention). The rest are small operations, each reading its input from GPU memory and writing it back. The new kernels fuse those into the ones around them:

- One kernel for the convolution, norms and gates before the recurrence.
- One for the recurrence.
- One for the norm and gate after it.
- One for RMSNorm, launched twice per layer.

That leaves 17 launches: the eight matrix multiplications, these five, and four small ones for the MLP's activation and the residuals.

![The GPU operations of one Gated DeltaNet layer and its MLP, in the order they're launched. The three dark ones in the new version also do the convolution, norms and gates around the recurrence.](charts/fused.svg)

[The appendix](#gated-deltanet) explains how the recurrence works, with the core of the new kernel for it.

flash-linear-attention also has fused kernels for the convolution, norms and gates, which Transformers doesn't use. So I compared three versions of the layer:

| Language model only, 70,000 tokens of history | Transformers | All flash-linear-attention | New kernels |
|---|---:|---:|---:|
| Prefill a 30-token question, without graphs | 49.0 ms | 55.9 ms | 20.8 ms |
| Prefill a second of video, in CUDA graphs | 12.8 ms | 10.4 ms | 12.9 ms |
| Decode one token, in CUDA graphs | 8.4 ms | 9.4 ms | 7.9 ms |

The new kernels are fastest without a graph, where launches are the bottleneck. Inside a graph, launches are already cheap. There, flash-linear-attention's are fastest for a second of video, and the new ones for a single token. So the graphs for video use flash-linear-attention's, and questions and decoding use the new ones.

**Result:** 31 to 36 streams. flash-linear-attention's kernels took it to 33, and the new ones took it from there to 36 and median TTFT from 51 to 24 ms.

### 5. Batch across streams {#5-batch-across-streams}

At 36 streams, the GPU is occupied for 930 ms of every second (93%), and 550 of those are spent on video. So the next step is to spend less GPU time on each second of video.

So far, each second of video goes through the language model on its own, which is only about 130 tokens. But at this load, several streams often have one waiting. Processing those in one pass would launch most kernels once for all of them, instead of once per stream.

The usual way to batch is to pad every sequence to the same length. But these streams are up to 18 minutes old, so their KV caches have very different lengths, and all of them would be padded to the longest.

Instead, the streams' tokens go one after another, without padding. The new Gated DeltaNet kernels take two lists: where each stream's tokens start, and the address of its recurrent state. Each stream gets its own thread blocks, all in the same launch.

The matrix multiplications and MLPs compute each token separately, so they don't need to know which stream it's from. Only attention still runs once per stream, because each one has its own KV cache:

![One second of video from each of three streams. Timestamps vary in length, so the token counts do too.](charts/batched.svg)

| Language model only, seconds of video waiting, one per stream | One after another, in CUDA graphs | One pass, launched normally |
|---|---:|---:|
| 1 | 10.4 ms | 18.9 ms |
| 2 | 21.1 ms | 21.1 ms |
| 4 | 42.6 ms | 29.4 ms |
| 8 | 82.6 ms | 49.4 ms |

The number of tokens changes from pass to pass, so a pass can't use CUDA graphs. That's why it's slower for one stream. But each stream after the first only adds 2 to 5 ms, instead of about 10.

Two streams take the same time either way. So when three or more are waiting, up to eight of them go through in one pass. Otherwise, they go through the graphs one at a time. A stream never waits for others to fill a batch. At 40 streams, 60% of the seconds of video shared a pass.

**Result:** 36 to 40 streams. Median TTFT goes from 24 to 29 ms, because with more streams, a question waits for other streams' video more often.

## What didn't work {#what-didnt-work}

**Calling the model less often.** The simplest fix for launch overhead is to process four seconds of video per call. With the earlier post's code, that fits 18 streams instead of 9. But when a question arrives, the video that's waiting has to be processed first, so median TTFT goes from 76 to 112 ms:

![A question that arrives with three seconds of video waiting. A sketch.](charts/calls.svg)

**8-bit integers.** I also tried an 8-bit integer format, converted back to BF16 before each attention call. Its error was only 0.5%, but at 137,000 tokens, attention took 13.9 ms per second of video, against 4.1 for FP8.

## What's the bottleneck now? {#whats-the-bottleneck-now}

The limit is GPU time again. At 40 streams, the GPU is occupied for 970 ms of every second (97%), and 69 of its 85 GB of memory are in use (82%). But that time is spent very differently from before:

![Out of every second, at the most streams each version kept up with. It's a separate minute from the one in the results, with a timer on every part, so the numbers differ slightly.](charts/work.svg)

With the earlier post's code, the GPU only ran kernels for 260 ms of every second (26%). Now it's 730 ms (73%). This is where the time goes:

| | Out of every second | Share |
|---|---:|---:|
| Questions, decoding | 380 ms | 38% |
| Video, vision encoder | 170 ms | 17% |
| Video, attention | 160 ms | 16% |
| Video, Gated DeltaNet and MLPs | 160 ms | 16% |
| Questions, prefill | 60 ms | 6% |
| Everything else in video | 40 ms | 4% |
| Idle | 30 ms | 3% |

The largest part is decoding. Each decode step takes about 10 ms, and it's still done for one stream at a time, so the GPU reads all of the language model's weights to compute a single token.

It's also what stops the 41st stream. Everything is processed in the order it arrives, and while one answer is being decoded, about seven more seconds of video come in from the other streams. A question that arrives after those has to wait for them, and p95 TTFT goes over the limit.

The next step would be to batch decoding across streams too, the way serving engines do. I haven't tried that yet.

## Limitations {#limitations}

- The baseline is the earlier post's code. A serving engine such as vLLM already has CUDA graphs and allocates its KV cache in blocks, so it has less to gain from the first two optimizations.
- The counts depend on the machine. The CPU launches the kernels, so its speed matters too. On [another H100](#on-a-second-h100), the same steps went from 8 streams to 36, and the 8-bit KV cache only added one of them, instead of five.
- Video is already decoded. A real deployment also has to decode 40 videos at once. If that slows down the thread that launches kernels, fewer streams would fit.
- One model. A model without recurrent layers has fewer small kernels, and would gain less from CUDA graphs and fused kernels.
- One workload. Streams older than 18 minutes have larger KV caches, and more than one question every 15 seconds would leave less time for video. Either way, fewer would fit.
- Mostly TV, sports and vlogs. Robot cameras or screen recordings could have keys and values with a wider range, and then more of them would be clipped in FP8.

## Conclusion {#conclusion}

The task was to answer questions about many live videos on one H100. Every stream sends two frames per second, Qwen3.5-4B has to encode and prefill them within a second of arriving, and a question can come in at any time.

With the earlier post's code, one H100 kept up with 9 streams. It had no GPU time left for a tenth, even though it only ran kernels for 260 ms of every second (26%). Most of the rest was launch overhead. With that reduced, the next limit was memory, most of it KV caches.

After the two quick wins and five optimizations, the same H100 serves 40 streams. Median TTFT went from 76 to 29 ms, and the median 16-token answer from 495 to 176 ms.

The optimizations reduced three things:

- Launch overhead. CUDA graphs cut the time the GPU is occupied with a second of video from 58 to 18 ms. Fused kernels cut the launches per Gated DeltaNet layer from 68 to 17, and the prefill of a question from 49 to 21 ms.
- KV cache memory. Virtual memory removed the empty part of the buffers, 20 GB at 19 streams, and FP8 halved the bytes per token.
- GPU time per second of video. Batching four streams in one pass takes 29 ms, instead of 43 one after another.

The order mattered too. Halving the KV cache first wouldn't have added a single stream, because the earlier post's code was limited by GPU time, with 38 of the 85 GB still free (45%).

The cost is complexity. This is custom code for one model, with graphs captured for one frame size, and a new model or resolution would need much of it redone.

The code for the optimizations, and the results of the stream and accuracy tests, are on [GitHub](https://github.com/colin-ho/streamvl).

## Appendix {#appendix}

### How streams were counted {#how-streams-were-counted}

Every stream is a different video. A stream that's 10 minutes old has already had the first 10 minutes of its video processed when the test starts, and plays on from there. 18 minutes is about what fits in Qwen's context window if every visual token is kept.

Each count is then a minute of real-time video on every stream, with frames already decoded. It passes if every second of video in the last 15 seconds finishes within a second of arriving, and latency stays under these limits:

| | TTFT, median | TTFT, p95 | Answer, median | Answer, p95 |
|---|---:|---:|---:|---:|
| Limit | 91 ms | 141 ms | 513 ms | 582 ms |

They're 10 ms above the slowest of three runs of the earlier post's code at 9 streams, whose p95 TTFT was 84, 96 and 131 ms.

A count has to pass twice, out of at most three tries, and the tables show the average of the two that passed. The first question arrives after 5 seconds, so each stream gets three or four in a minute. Every setup is measured on the same machine, one after another.

Calling the model every 4 seconds is the exception. It has no latency limits, and each group of four only has to finish within a second of its last one arriving.

### Every step in detail {#every-step-in-detail}

At the most streams each step kept up with. Work per second of video is how long the GPU is occupied with it, vision encoder included. The last column is what failed with one more: video finishing late, latency over the limit, or memory.

| | Streams | Work per second of video | TTFT, median / p95 | Answer, median / p95 | What stopped the next one |
|---|---:|---:|---:|---:|---|
| The earlier post's code | 9 | 77 ms | 76 / 90 ms | 495 / 515 ms | Video |
| + FlashAttention 3 | 9 | 73 ms | 67 / 91 ms | 494 / 526 ms | Video |
| + GPU preprocessing | 10 | 58 ms | 56 / 62 ms | 474 / 500 ms | Latency |
| + CUDA graphs | 19 | 18 ms | 49 / 54 ms | 184 / 194 ms | Memory |
| + Virtual memory | 26 | 19 ms | 48 / 56 ms | 185 / 200 ms | Memory |
| + 8-bit KV cache | 31 | 18 ms | 53 / 101 ms | 214 / 261 ms | Video |
| + flash-linear-attention's kernels for video | 33 | 16 ms | 51 / 100 ms | 212 / 258 ms | Video |
| + New kernels for questions | 36 | 15 ms | 24 / 86 ms | 173 / 237 ms | Latency |
| + Batching across streams | 40 | 14 ms | 29 / 84 ms | 176 / 231 ms | Latency |
| The earlier post's code, called every 4 seconds | 18 | 21 ms | 112 / 160 ms | 528 / 582 ms | Video |
{.wide}

### On a second H100 {#on-a-second-h100}

I ran the same steps on another H100 80 GB. Modal picks the machine, and on this one, the GPU takes the same time for the same work but waits longer for its CPU: 44 ms per second of video in the language model with the earlier post's code, instead of 33.

Its latency limits come from the earlier post's code there: 100 and 134 ms for median and p95 TTFT, and 600 and 639 ms for answers.

| | Streams | Work per second of video | TTFT, median / p95 | Answer, median / p95 | What stopped the next one |
|---|---:|---:|---:|---:|---|
| The earlier post's code | 8 | 84 ms | 84 / 111 ms | 584 / 614 ms | Video |
| + FlashAttention 3 | 7 | 86 ms | 69 / 93 ms | 578 / 610 ms | Latency |
| + GPU preprocessing | 9 | 70 ms | 72 / 83 ms | 584 / 611 ms | Video |
| + CUDA graphs | 20 | 18 ms | 59 / 64 ms | 196 / 207 ms | Memory |
| + Virtual memory | 26 | 19 ms | 58 / 68 ms | 196 / 208 ms | Memory |
| + 8-bit KV cache | 27 | 19 ms | 63 / 101 ms | 261 / 299 ms | Latency |
| + flash-linear-attention's kernels for video | 28 | 18 ms | 67 / 107 ms | 265 / 302 ms | Video |
| + New kernels for questions | 31 | 17 ms | 31 / 85 ms | 212 / 266 ms | Latency |
| + Batching across streams | 36 | 14 ms | 67 / 117 ms | 249 / 307 ms | Latency |
| The earlier post's code, called every 4 seconds | 14 | 24 ms | 129 / 138 ms | 629 / 649 ms | Video |
{.wide}

Three things are different from the first H100:

- FlashAttention 3 alone lost a stream. At 8 streams, all the video finished in time in both tries, but the p95 answer was over the limit by 10 and 23 ms.
- The 8-bit KV cache only added one stream. Its extra launches cost more when each one takes the CPU longer, so a decode step went from 9.0 to 13.0 ms. GPU time became the limit almost as soon as there was memory to spare, but the next two steps need the memory it frees.
- Batching raised median TTFT at the highest count. It's still 30 ms at 34 streams, but 67 at 36.

The bottleneck ends up being the same. At 36 streams, the GPU is occupied for 970 ms of every second (97%), and decoding is the largest part, at 420 ms (42%).

### FlashAttention 3 {#flashattention-3}

FlashAttention 2 [only reaches 35%](https://tridao.me/blog/2024/flash3/) of an H100's peak throughput. It loads data, multiplies and computes the softmax one after another.

Version 3 is a rewrite for the H100's generation of GPUs, Hopper. Some threads load the next block of keys and values with Hopper's asynchronous copy unit (TMA), while others multiply the current one with its new matrix instructions (WGMMA). The softmax of one group of threads also overlaps with the matrix multiplications of another. So the matrix units spend less time idle.

For a second of video, the attention layers run 1.6× faster with 16,000 tokens of history, and 2.9× with 138,000:

![Time in the eight attention layers for 133 new tokens, which is one second of video and its timestamp, by tokens of history.](charts/attention.svg)

That includes changing one setting, `num_splits`. Qwen uses grouped-query attention: it has 16 query heads, but only 4 key/value (KV) heads, each shared by 4 of them. A second of video is 133 new tokens, so each KV head has 4 × 133 = 532 rows of Q to compute attention for.

FlashAttention cuts those rows into tiles of 128. That makes 5 per KV head, and 20 in total. Each tile is computed by one thread block, a group of threads that runs on a single streaming multiprocessor (SM). The H100 has 132 SMs, so 112 of them are idle, while the other 20 each go through a whole KV cache.

Smaller tiles wouldn't fix that. With 64 rows, there would still be only 36, and each would have to read the whole KV cache.

Setting `num_splits` to 0 lets the library [split K and V too](https://github.com/Dao-AILab/flash-attention/blob/main/hopper/heuristics.h), by position in the KV cache. For a second of video, its rule picks 6 splits, so each tile gets 6 thread blocks.

Each one computes the softmax over its own range, and a second kernel combines the 6 partial outputs, weighted by the sum of the exponentiated scores in each range. That puts 120 SMs to work:

![Attention for one KV head, with 138,000 tokens of history. Each box is one thread block: a tile of Q against a range of K and V.](charts/splits.svg)

### FP8 scales {#fp8-scales}

Values are divided by a scale before they're stored, and FlashAttention multiplies it back in. There's one scale for the keys and one for the values of each KV head, in each layer.

The best scale depends on the largest value, and in a live stream, most of the video hasn't happened yet. So the scales are set from the first second of video, with room for values twice as large. Over ten 17-minute videos, 122 of about 22 billion later values didn't fit and were clipped.

### Gated DeltaNet {#gated-deltanet}

Full attention stores the keys and values of every past token, `K` and `V`. So its memory, and the time for each new token, grow linearly with the length of the history. Gated DeltaNet stores a single state instead, and its size is fixed.

For a query `q`, full attention computes:

<pre><code>out = softmax(q @ K.T / sqrt(d)) @ V
</code></pre>

Linear attention drops the softmax. What's left is only matrix multiplications, so `K` and `V` can be multiplied first:

<pre><code>out = (q @ K.T) @ V
    = q @ (K.T @ V)
    = q @ S
</code></pre>

So `K` and `V` are condensed into one matrix, `S`. In Qwen, it's 128 × 128 for each of the layer's 32 heads, however many tokens there are.

`S` is updated once for every token, just before that token's output is computed. Plain linear attention adds `outer(k, v)`, the token's own part of `K.T @ V`. But then every past token stays in the sum at full weight, however old it is. Gated DeltaNet changes the update in two ways:

- **Decay:** `S` is first multiplied by a number between 0 and 1, so the weight of older tokens shrinks. The number isn't fixed. Each head computes it from the new token, with a learned projection, so the model decides at every token how much of `S` to keep.
- **Delta rule:** instead of `v`, it adds the difference between `v` and `k @ S`, which is what `S` already returns for that key. `beta`, also between 0 and 1 and computed from the token, sets how much of the difference is added. Keys are normalized to length 1, so at 1, `k @ S` is exactly `v` after the update. At 0, nothing is added.

For each token, that makes four steps:

1. Apply the decay: `S = decay * S`
2. Multiply the key by the state: `old = k @ S`
3. Update the state: `S = S + outer(k, beta * (v - old))`
4. Compute the output: `out = q @ S / sqrt(128)`

This is a recurrence: the state after each token is computed from the state after the one before. So the tokens have to be processed in order.

#### Inside the recurrence kernel {#inside-the-recurrence-kernel}

The new kernel loops over the tokens on the GPU, so the four steps take one launch per layer, however long the question is. The tokens have to go in order, but the columns of `S` are never combined with each other. So each thread block takes 4 of the 128 columns, and its 32 threads take 4 rows each:

![Each thread multiplies 4 numbers of the query by its 4 × 4 part of the state. This shows 4 blocks of 4 threads, one after another. The real kernel has 32 blocks of 32 threads for each of the 32 heads, all in one launch.](charts/threads.svg)

Each thread only has 4 of the 128 rows, so the threads add up their parts of `k @ S` and `q @ S`. They do that once per token, before the update, and add what the update changes in the output, `(q @ k) * change`, afterwards:

<figure><pre><code>for (int i = first; i &lt; last; i++) {  // every token, in order
    float KS[COLUMNS] = {}, QS[COLUMNS] = {}, QK = 0;
    for (int r = 0; r &lt; ROWS; r++) {
        int row = threadIdx.x * ROWS + r;
        k[r] = K[i][row];
        for (int c = 0; c &lt; COLUMNS; c++) {
            S[r][c] *= decay[i];               // 1. decay
            KS[c] += k[r] * S[r][c];           // 2. k @ S
            QS[c] += Q[i][row] * S[r][c];
        }
        QK += Q[i][row] * k[r];
    }
    sum_over_threads(KS, QS, QK);
    for (int c = 0; c &lt; COLUMNS; c++) {
        float change = beta[i] * (V[i][c] - KS[c]);
        for (int r = 0; r &lt; ROWS; r++)
            S[r][c] += k[r] * change;          // 3. update
        if (threadIdx.x == c)                  // 4. output
            out[i][c] = (QS[c] + QK * change) * SCALE;
    }
}
</code></pre><figcaption>The core of the kernel, without loading and saving <code>S</code> and the conversions from and to BF16. <code>COLUMNS</code> and <code>ROWS</code> are 4, and <code>SCALE</code> is 1 / sqrt(128).</figcaption></figure>

### Accuracy with a long history {#accuracy-with-a-long-history}

The 280 LVBench questions are asked right after the video shows the answer, and again 10 minutes later. The differences are from FlashAttention 3 alone, in points, with 95% intervals, and computed before rounding:

| | Right away | Difference | 10 minutes later | Difference |
|---|---:|---:|---:|---:|
| + FlashAttention 3 | 77.1% | | 73.6% | |
| + 8-bit KV cache | 76.6% | −0.5 (−1.1 to 0.0) | 73.7% | +0.1 (−0.5 to +0.7) |
| The final version | 76.8% | −0.4 (−0.9 to +0.2) | 73.8% | +0.3 (−0.3 to +0.9) |
{.wide}

On the 1,151 questions from StreamingBench and OVO-Bench, the 8-bit KV cache changed accuracy by −0.2 points (−0.6 to +0.2).
