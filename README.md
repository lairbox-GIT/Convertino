# Convertino `v0.1.1-alpha`

Convertino is a straightforward Windows GUI for converting videos with FFmpeg.

> **Project status: Alpha 0.1.1**
>
> This is experimental software and may contain bugs. Keep backups of your
> original media. Use at your own risk.

<p align="center">
  <img src="assets/grumpyware-badge.jpg" alt="Grumpy Ware logo" width="180">
</p>

<p align="center">
  <img src="assets/Screenshot.png" alt="Convertino screenshot" width="750">
</p>

## Features

- Convert individual videos or process a batch from a queue.
- Save the queue between runs. Completed items stay completed; interrupted or
  unfinished conversions can be resumed, with each item retaining its template
  and output path.
- Apply one conversion template to the entire queue.
- Preserve the source resolution and frame rate with **Originale** settings.
  Resolution presets rescale video, and frame rate changes only when requested.
- Convert all audio tracks by default, or select tracks by language tags such as
  `ita,eng`. Untagged tracks are included by default.
- Copy audio without re-encoding, or copy the video stream to remux without
  re-encoding it.
- Estimate output size for Constant Bitrate (CBR), use supported hardware
  encoders, and add FFmpeg output options.
- Use the interface in Italian, English, French, German, or Spanish.

## What's new in Alpha 0.1.1

- Video conversion keeps the source resolution and frame rate when using the
  original settings.
- Audio tracks can be selected by language.
- The conversion queue persists across restarts and supports resuming unfinished
  work.
- Templates can be applied to all queued videos at once.

## Requirements

- Windows
- Python and the packages listed in `requirements.txt` when running from source
- FFmpeg available on `PATH` or in the project directory

## Run from source

```bash
git clone https://github.com/lairbox-GIT/Convertino.git
cd Convertino
python -m pip install -r requirements.txt
python main.py
```

On Windows, `Convertino.bat` can also be used to launch the application.

## Additional options

- **Copia** for the audio codec keeps audio streams without re-encoding.
- **Copia traccia video** remuxes the original video stream; video filters,
  resolution, and frame-rate settings are ignored.
- Audio language tags are matched against stream metadata. Leave the field
  empty to keep all audio tracks.
- **Riallinea timestamp audio/video** can help with missing timestamps and
  timing drift. It requires video re-encoding and cannot be combined with audio
  copy.
- **Opzioni FFmpeg aggiuntive** accepts FFmpeg output arguments, for example
  `-movflags +faststart`. Arguments are passed directly to FFmpeg without
  invoking a shell; quote values containing spaces.

## Contributing and feedback

Suggestions, bug reports, and pull requests are welcome. Translation catalogs
are in `locale/`.

## License

Convertino is distributed under the MIT License. See [LICENSE](LICENSE).
