# Recorded riktig-py refactorings

Every commit that changes `python/tennis1.py` on this branch was made by [riktig-py](https://github.com/RiktigRefactor/RiktigRefactor.Python), driven as a library, with no manual edits.
Each such commit adds its recording, `python/refactorings/NN-*.jsonl` (riktig batch format), and names the riktig version and input hash in its trailers.

- `kata.py`: locate by regex, run the requests as one all-or-nothing batch, test, then commit the change with its recording.
- `chain.py`: the Tennis 1 chain.
- `replay.py REPO BASE`: replays each commit's recording on its parent (it must reproduce the commit exactly), then the whole chain from `BASE` (it must reproduce `HEAD`).

```shell
cd riktig && path/to/RiktigRefactor.Python/.venv/bin/python replay.py .. main
```

Paths in `kata.py` are set for the author's machine.
