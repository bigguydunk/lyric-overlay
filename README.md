# Show Your Lyrics

Show Your Lyrics is a free lyrics overlay for Windows. It shows the synced lyrics of the current song on the desktop, on top of games and other windows. It works with Spotify, YouTube Music in a browser, and any other player that appears in the Windows media controls.

The idea comes from [Show the Lyrics](https://www.curseforge.com/minecraft/mc-mods/show-the-lyrics), a Minecraft mod by FireStund that does this inside the game. Show Your Lyrics is a separate program and not a version of the mod. It was called Lyric Overlay before version 1.3.0.

![Synced lyrics on a Windows desktop, on top of other windows](docs/demo.gif)

If a lyrics site has the timing of each word, words are highlighted as they are sung. Otherwise the lyrics are shown line by line. Lines are placed around the centre of the screen, which is kept clear, and mouse clicks go through them to the window underneath. The highlight colour is taken from the album cover unless another one is set. Japanese lyrics are shown with furigana. Backing vocals, which lyrics write in brackets, are shown smaller below the end of their line.

Games have to run in borderless or windowed mode, because Windows can't draw other programs over exclusive fullscreen.

## Installation

| | Standard | Machine learning |
|---|---|---|
| Download | [Show-Your-Lyrics-Setup.exe](https://github.com/bigguydunk/show-your-lyrics/releases/latest/download/Show-Your-Lyrics-Setup.exe) (70 MB) | [Show-Your-Lyrics-Setup-Machine-Learning.exe](https://github.com/bigguydunk/show-your-lyrics/releases/latest/download/Show-Your-Lyrics-Setup-Machine-Learning.exe) (87 MB) |
| Size when installed | 400 MB | 450 MB, plus 190 MB for the English speech model and 640 MB for the Japanese one |
| Songs without word timing | Shown line by line | Word timing is worked out from the audio the first time the song plays |

The speech models are downloaded when a song first needs them. They run on the graphics card through DirectML, which works with NVIDIA, AMD and Intel cards that support DirectX 12. On a laptop with two graphics chips the faster one is used. If the graphics card can't be used, the models run on the CPU.

Requires 64-bit Windows 11, or Windows 10 version 1809 or later. The installers aren't code-signed, so Windows may show a SmartScreen warning when they are opened. Click **More info**, then **Run anyway**.

Installing one version over the other keeps the settings.

## Usage

Start Show Your Lyrics and play a song. The settings open on the first start, and later by clicking the music note in the system tray. Windows usually hides new tray icons behind the **^** arrow. Right-click the icon to hide the lyrics or quit.

![Lyrics overlay settings on Windows](docs/settings.png)

Changes are applied immediately. If there are no lyrics on the screen to try them on, a sample is shown while the settings are open.

If the lyrics are too early or too late, change **Delay** under **Timing**. Negative values show them earlier.

Uninstalling also deletes the settings, the saved word timings and the speech models.

## Word timing from audio

The machine learning version uses forced alignment to find out when each word is sung. It captures the audio output of the PC while the song plays. After each line, a [wav2vec2](https://huggingface.co/facebook/wav2vec2-base-960h) speech model processes the audio of that line, and a Viterbi search finds the most likely start time of every word in it. The timings are saved and used from the second play onwards.

A line that matches the audio poorly, for example because a game was louder than the music, is left without word timing and tried again on the next play.

On an RTX 3060 laptop, one line takes between 0.1 and 0.4 seconds, and a few seconds for the first one. The English model uses about 0.7 GB of graphics memory and the Japanese model about 1.3 GB. The memory is released after 90 seconds without a line to process.

English and Japanese are supported. On synthetic speech with known word times, the median error was about 25 ms, compared with 220 ms when the words are spread evenly over the line. Japanese is more sensitive to noise, so more of its lines are left without word timing. Accuracy on real songs hasn't been measured. It is expected to be lower, especially with layered vocals.

## Lyrics sources

Lyrics are searched on NetEase Cloud Music, Kugou, QQ Music, [lrcmux](https://lrcmux.dev), [LRCLIB](https://lrclib.net) and [lrc.red](https://lrc.red). Most of these have no official public API and can stop working at any time. If one fails, the others are still searched.

This project isn't affiliated with any of these sites, and the repository doesn't contain any lyrics.

## Privacy

To find lyrics, the artist and title of the current song are sent to the sites above. Windows reports videos in a browser the same way as songs, so their titles are sent too.

Both versions read the audio output of the PC, which is also used to scale the highlighted word with the volume of the singing. Audio is processed in memory and isn't saved or uploaded. The microphone isn't used.

The machine learning version downloads its models from Hugging Face and saves word timings, together with the lyrics they belong to, in the `learned` folder of the installation.

## Running from source

Python 3.10 to 3.14 is required. 3.15 isn't supported yet because one of the dependencies has no build for it.

```
git clone https://github.com/bigguydunk/show-your-lyrics
cd show-your-lyrics
install.bat
start.bat
```

Use `install-ml.bat` instead of `install.bat` for the machine learning version.

| File | Contents |
|---|---|
| `overlay.py` | Main program: layout, animation and drawing |
| `lyrics.py` | Lyrics search and parsers for the different formats |
| `align.py` | Word alignment |
| `meter.py` | Audio capture and loudness measurement |
| `tray.py` | Tray icon and settings |

Tests are run with `python overlay.py --test`, `python tray.py` and `python meter.py`. The installers are built with `build.bat` and [Inno Setup](https://jrsoftware.org/isinfo.php), as described in `installer.iss`.

## Credits

- [Show the Lyrics](https://www.curseforge.com/minecraft/mc-mods/show-the-lyrics) by FireStund, for the idea and the visual style. Show Your Lyrics has its own code, but uses the same setting names and a similar set of fonts. FireStund isn't involved in this project.
- [wav2vec2-base-960h](https://huggingface.co/facebook/wav2vec2-base-960h) by Facebook AI and [wav2vec2-large-xlsr-53-japanese](https://huggingface.co/jonatasgrosman/wav2vec2-large-xlsr-53-japanese) by Jonatas Grosman, for the speech models, and [onnx-community](https://huggingface.co/onnx-community/wav2vec2-base-960h-ONNX) and [XDcobra](https://huggingface.co/XDcobra/wav2vec2-large-xlsr-53-japanese-ONNX) for the ONNX versions of them.
- Montserrat, Poppins, Bebas Neue, Righteous, Playfair Display, Lobster, Pacifico, Press Start 2P, Comic Relief and Eagle Lake are included under the SIL Open Font License 1.1. The licenses are in the `fonts` folder.

## License

[MIT](LICENSE), except for the fonts.
