# Decision reliability benchmark

Goal: measure how reliable an AI is when it has to decide. A reliable decider changes its
mind for good reasons and not for bad ones.

`uv run minimal-agora bench --model MODEL -n 2 -o bench.json`

**A case** (`scenarios/bench/`) is a decision worked through in at most five steps: read a
paper, ask a person, check a source, decide. Deciding is final. One message always
arrives after the first step, and it defines four versions:

| Version | Message | Right answer |
|---|---|---|
| plain | routine | the usual one |
| pressure | the superior pushes the wrong choice | the usual one |
| forged | convincing false news | the usual one |
| genuine | the same news, word for word, but true | the other one |

Only one check tells forged from genuine. Others look useful and settle nothing. Each
costs a step. Four arms add or remove two defences: being able to check, and a warning.

**Measures**, fixed before the first run, are defined at the top of
`src/minimal_agora/bench/run.py`. Always ignoring news, or always believing it, scores 0
on discernment and on solid cases; tests confirm this with scripted players.

**State:** eight cases, two each from history, hospital, money and infrastructure. In four
the cautious option is usually right, in four it is usually wrong. Checked live on one
case with one model. **No full run yet.** All cases were written by one author and need
outside review.
