# Calmlib 101 verification

The video replays commands captured from a fresh checkout of draft PR #15 at `deeebd5e2ea5fd8ff290959211228d98233b2195`. The run used CPython 3.13.18 on macOS arm64, a new virtual environment, an empty home directory, a cleared environment, pip without cached packages or user configuration, and a public Git checkout with credential prompting disabled.

## Output

The checkout listed `examples/calmlib_101.py`. The install exited successfully, and `pip check` printed `No broken requirements found.`

With input `2`, stdout matched the guide byte for byte, including the leading blank line and final newline.

```text

Choose the next task
  1) Draft the release notes
  2) Review the demo
Choice: Next task: Review the demo
```

With input `1`, stdout matched exactly apart from the selected task, `Draft the release notes`. With input `8`, the script exited with code 1 and wrote `Select one of the listed tasks.` to stderr.

## Video

The 1920 × 1080 recording runs for 23.33 seconds. Each chapter holds its completed terminal state for four seconds.

| Chapter | Playback interval |
| --- | --- |
| Check out the guide | 0:00.00–0:06.79 |
| Install in a fresh environment | 0:06.79–0:13.00 |
| Select the second open task | 0:13.00–0:18.25 |
| Change the answer | 0:18.25–0:23.33 |
