`Lyric-Overlay-Setup.exe` is the standard version. `Lyric-Overlay-Setup-Machine-Learning.exe` can also work out word timing from the audio, for songs that only have line timing. The differences are listed in the [README](https://github.com/bigguydunk/lyric-overlay#installation).

The installers aren't code-signed, so Windows may show a SmartScreen warning. Click **More info**, then **Run anyway**.

Changes in 1.2.0, all in the machine learning version:

- The speech models run on the graphics card (NVIDIA, AMD or Intel, through DirectML) instead of the CPU. The CPU is only used if that fails.
- The installer, the installed program and the speech models are smaller. The models are downloaded again once after updating, and the old ones are deleted.
- Correct word timing for Japanese lines was often rejected as inaccurate and not saved. This is fixed.
