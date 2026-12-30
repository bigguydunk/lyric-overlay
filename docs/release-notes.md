`Show-Your-Lyrics-Setup.exe` is the standard version. `Show-Your-Lyrics-Setup-Machine-Learning.exe` can also work out word timing from the audio, for songs that only have line timing. The differences are listed in the [README](https://github.com/bigguydunk/show-your-lyrics#installation).

The installers aren't code-signed, so Windows may show a SmartScreen warning. Click **More info**, then **Run anyway**.

Changes in 1.3.0:

- Lyric Overlay is now called Show Your Lyrics. Installing it over Lyric Overlay replaces it and keeps the settings and saved word timings.

Changes in 1.2.1:

- Backing vocals, which lyrics write in brackets, are shown small and next to the line they belong to in every arrangement. Before, **Scattered words** placed them anywhere, and backing vocals on a line of their own could appear away from it.
- Some lyrics sites leave out the brackets. They are restored from the copy on LRCLIB if it has them.
- The "Title - Artist" line at the start, section names such as "[Chorus]" and credits are no longer shown as lyrics.

Changes in 1.2.0, all in the machine learning version:

- The speech models run on the graphics card (NVIDIA, AMD or Intel, through DirectML) instead of the CPU. The CPU is only used if that fails.
- The installer, the installed program and the speech models are smaller. The models are downloaded again once after updating, and the old ones are deleted.
- Correct word timing for Japanese lines was often rejected as inaccurate and not saved. This is fixed.
