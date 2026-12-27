# Lyric Overlay

Lyrics on top of the Windows desktop, over games and everything else, with each word lighting up as it's sung.

![Demo](docs/demo.gif)

Works with whatever Windows shows as playing: Spotify, a browser tab, most music players.

- **Stays out of the way.** Every line finds its own free spot. The middle of the screen stays clear, and clicks go straight through.
- **Follows the music.** Colours come from the album cover, and the sung word swells and shakes with how loud the singing is.
- **Reads Japanese.** Words are split properly, with furigana over the kanji.
- **Adjustable.** 6 layouts, 10 bundled fonts, animations, colours, timing and multiple monitors. Changes show on the screen right away.

![The settings sidebar next to the lyrics](docs/settings.png)

## Install

Download one of the two installers and open it. Nothing else is needed.

| | [**Lyric Overlay**](https://github.com/bigguydunk/lyric-overlay/releases/latest/download/Lyric-Overlay-Setup.exe) | [**Lyric Overlay with machine learning**](https://github.com/bigguydunk/lyric-overlay/releases/latest/download/Lyric-Overlay-Setup-Machine-Learning.exe) |
|---|---|---|
| Songs with word timing online | Word by word | Word by word |
| Songs with only line timing | Whole lines appear on time | Whole lines on the first play, word by word from then on |
| Download | 69 MB | 214 MB |
| Disk space | 400 MB | 0.9 GB, plus 360 MB for the English speech model and 1.2 GB for the Japanese one, downloaded when first needed |
| Graphics card | Not needed | Not needed |

To switch versions later, install the other one over it. The settings stay.

Needs 64-bit Windows 10 or 11. Windows may warn that it doesn't recognise the app, because the installer isn't signed. It is built from this repository by GitHub Actions. To open it anyway, choose **More info > Run anyway**.

The settings slide in at the right edge of the screen on the first start. After that, click the note icon in the tray to open or close them. If it isn't there, look under the **^** arrow. With nothing playing, a sample song shows what each setting does.

To uninstall, use **Settings > Apps > Installed apps** in Windows. This also removes the settings, the learned songs and the speech models.

Games need to run in borderless or windowed mode, since nothing can be drawn over exclusive fullscreen.

## How it learns a song

This part is only in the version with machine learning. Many songs already have word-by-word timing online. For the rest, only the start of each line is known, and the words are worked out like this:

1. While the song plays, the overlay listens to what the speakers play. The microphone is never used.
2. When a line has been sung, a [wav2vec2](https://huggingface.co/facebook/wav2vec2-base-960h) speech model scores which sounds are heard at each moment.
3. The words are already known, so the only question is when each one starts. A Viterbi search finds the best fit.
4. Lines the model is unsure about, for example because a game was louder than the music, are dropped and tried again on the next play.

In a test with synthetic speech and exactly known word times, the typical error was 20 ms, against 220 ms for spreading the words evenly. Singing is harder than speech, so expect it to be less exact on real songs, and least exact on heavily layered vocals. English and Japanese are supported.

## Privacy

- The artist and title of whatever is playing are sent to the lyrics sites below. That includes the titles of videos in a browser.
- Sound is only kept in memory while a song is being learned. It is never saved or sent anywhere.
- Learned word times are saved in the `learned` folder, together with the words they belong to.

## Where the lyrics come from

NetEase Cloud Music, Kugou, QQ Music, [lrcmux](https://lrcmux.dev), [LRCLIB](https://lrclib.net) and [lrc.red](https://lrc.red). Most of these are unofficial interfaces that may change or stop working, so a site that doesn't answer is skipped. This project isn't affiliated with any of them. Lyrics belong to their respective owners, and none are included here.

## Code

| File | What it does |
|---|---|
| `overlay.py` | Layout, animation, drawing and the overlay windows |
| `lyrics.py` | Finding lyrics and reading each site's format |
| `align.py` | The machine learning part |
| `meter.py` | Listening to the speakers and measuring how loud the singing is |
| `tray.py` | Tray icon and settings sidebar |

To run it from the code, install [Python 3.14](https://www.python.org/downloads/release/python-31411/) (3.10 to 3.14 work, 3.15 doesn't yet), open `install.bat` or `install-ml.bat`, then `start.bat`.

`python overlay.py --test`, `python tray.py` and `python meter.py` run the checks. `build.bat` and `installer.iss` make the installers.

## Credits

The idea and the look come from **[Show the Lyrics](https://www.curseforge.com/minecraft/mc-mods/show-the-lyrics) by FireStund**, a Minecraft mod that puts synced lyrics in the game world. Anyone who plays Minecraft should get the original. Lyric Overlay is a separate program for the desktop, with its own code, and isn't affiliated with or endorsed by FireStund. Its settings use the same names as the mod's, and the choice of fonts follows it too.

The bundled fonts are Montserrat, Poppins, Bebas Neue, Righteous, Playfair Display, Lobster, Pacifico, Press Start 2P, Comic Relief and Eagle Lake.

Speech models: [wav2vec2-base-960h](https://huggingface.co/facebook/wav2vec2-base-960h) by Facebook AI and [wav2vec2-large-xlsr-53-japanese](https://huggingface.co/jonatasgrosman/wav2vec2-large-xlsr-53-japanese) by Jonatas Grosman.

## License

The code is under the [MIT License](LICENSE). The fonts are under the SIL Open Font License 1.1, with each font's license next to it in `fonts`.
