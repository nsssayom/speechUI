<h1 align="center"><img src="public/favicon.svg" height="44" alt="" align="top"> speechUI</h1>

<p align="center">A web UI for OpenAI-style speech servers: read text aloud in any voice, save cloned and designed voices, and transcribe audio.</p>

<p align="center">
  <a href="https://github.com/nsssayom/speechUI/actions/workflows/ci.yml"><img src="https://github.com/nsssayom/speechUI/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT"></a>
</p>

<p align="center">
  <img src="docs/light.png" width="420" alt="speechUI, light theme">
  <img src="docs/dark.png" width="420" alt="speechUI, dark theme">
</p>

Many local servers now speak OpenAI's audio API: `POST /v1/audio/speech` for text to speech and `POST /v1/audio/transcriptions` for speech to text. speechUI is a front end for those two endpoints. It sends nothing but the standard fields (plus the common extensions for cloning and sampling), so it works with any server that implements them, such as [oMLX](https://github.com/jundot/omlx), and adds what the API leaves to clients: saved voices, a history and exports.

## Features

- **Speak:** up to 4096 characters (OpenAI's limit) in a built-in voice, a described voice ("a calm narrator, low and slow"), a cloned voice or a saved one. Pick the model, language and format (MP3, WAV, Opus, AAC, FLAC, PCM).
- **Hear it as it is made:** with WAV, playback starts with the first chunk the server streams.
- **Every setting:** speed, temperature, top-p, top-k, repetition penalty, length cap, and guidance and steps for diffusion models. Unset means the server's default.
- **Saved voices:** clone from a recording or an upload, or design one from a description, then use it by name. See [Saved voices](#saved-voices).
- **Transcribe:** drop, upload or record audio or video. Language, prompt and temperature; plain text, JSON, SRT and VTT; segments with timestamps.
- **History:** every take and transcript is kept, searchable, and can be replayed, downloaded or reused with its settings.
- **Nothing hidden:** the exact request as curl, with a saved voice spelled out.
- **Phone-sized:** a bottom tab bar under 640 px; recording and streaming work in iOS Safari.

## Quick start

Requirements: Node 20+ with [pnpm](https://pnpm.io), and Python 3 for the server (standard library only; CI runs 3.12).

```sh
git clone https://github.com/nsssayom/speechUI.git
cd speechUI
pnpm install
pnpm build

python3 server/server.py --endpoint local=http://127.0.0.1:8000 --key local=@/path/to/api.key
```

Open <http://127.0.0.1:8891>. The endpoint's speech and transcription models appear in the menus once the server can reach it.

## Connecting a server

`--endpoint NAME=URL` takes the server's base, without `/v1`. Give `--key NAME=KEY` or `NAME=@FILE` when it needs one; the browser never sees it. Repeat both for several servers; a menu in the header then switches between them.

speechUI reads `GET /v1/models` to tell speech models from transcription models (by `model_type` such as `audio_tts` / `audio_stt`, or `type`). A server that says nothing gets every model offered both ways. Built-in voices come from `GET /v1/audio/voices?model=`, when the server has it; otherwise the voice is typed.

Only four routes are forwarded: `GET /v1/models`, `GET /v1/audio/voices`, `POST /v1/audio/speech` and `POST /v1/audio/transcriptions`. Speech requests are trimmed to known fields before they leave.

| Field | Standard | Notes |
|---|---|---|
| `model`, `input`, `voice`, `instructions`, `response_format`, `speed`, `stream_format` | OpenAI | |
| `language`, `temperature`, `top_p`, `top_k`, `repetition_penalty`, `max_tokens` | common extension | Sent only when set. |
| `ref_audio`, `ref_text` | common extension | Voice cloning: a clip (base64 WAV) and what it says. |
| `cfg_scale`, `ddpm_steps` | model-specific | Guidance and steps for diffusion speech models. |

## Saved voices

OpenAI's API names a custom voice by id: `"voice": {"id": "voice_…"}`. speechUI keeps such voices itself, per person, and expands them before the request leaves:

| Kind | Made from | Sent as |
|---|---|---|
| Clone | 3–60 s of one person speaking (the app trims silence and keeps up to 30 s), what they say (filled in by transcribing the clip), an optional style | `ref_audio` + `ref_text` (+ `instructions`) |
| Design | A description of the voice | `instructions` |

Cloning needs the speaker's consent: the app asks for it, and the API refuses a clone without `"consent": true`. Each person can keep 50 voices. The same ids work from your own scripts through the server's proxy:

```sh
curl http://127.0.0.1:8891/proxy/local/v1/audio/speech -H 'Content-Type: application/json' -H 'X-SUI: 1' \
  -d '{"model": "my-tts", "input": "Hello there.", "voice": {"id": "voice_0123456789abcdef"}}' -o hello.mp3
```

## Configuration

Everything is a flag on `server/server.py`:

| Flag | Default | |
|---|---|---|
| `--endpoint NAME=URL` | none | Speech server to proxy. Repeatable. |
| `--key NAME=KEY` or `NAME=@FILE` | none | Bearer key for that endpoint. |
| `--db FILE` | `~/.local/share/speechui/speechui.db` | Accounts, saved voices and history. `--db ''` keeps nothing (no voices, no history, no accounts). |
| `--max-chars N` | 4096 | Longest text one request may speak. |
| `--max-upload-mb N` | 25 | Largest file to transcribe. |
| `--keep N`, `--keep-mb N` | 200, 500 | Takes and transcripts kept per person, and the audio kept, newest first. |
| `--api-url URL` | the endpoint | Public base of the same API (`…/v1`), shown in the curl snippets. |
| `--host`, `--port` | `127.0.0.1`, `8891` | Where to listen. |
| `--allow-any-host` | off | Accept non-loopback `Host` headers, for a LAN address or a reverse proxy. |

Environment: `SPEECHUI_DB` sets the database and `SPEECHUI_DIST` the folder of built files (default `./dist`).

## Accounts and sign-in

As in [decisionUI](https://github.com/nsssayom/decisionUI#accounts-and-sign-in): off until the first account exists, then every `/api` and `/proxy` call needs a session, and voices and history are per person.

```sh
python3 server/server.py --db speechui.db user add ann --admin     # asks for a password (12+ characters)
python3 server/server.py --db speechui.db user list                # also: passwd, rm, disable, enable, logout-all
```

Behind a proxy, add `--public-origin https://speech.example.com` (and `--client-ip-header X-Real-IP` when the proxy is on the same machine). For single sign-on through an OpenID Connect provider (Pocket ID, Authelia, Keycloak…), register the redirect URL `https://speech.example.com/auth/callback` and add `--oidc-issuer`, `--oidc-client-id`, `--oidc-client-secret` and optionally `--oidc-groups` and `--oidc-admin-group`.

Every write from the app carries an `X-SUI: 1` header, which a page on another site can't add. Your own scripts need it on POST, PATCH and DELETE, and a session cookie when accounts are on.

## Development

```sh
pnpm install
pnpm dev                                    # app on :5174; /api and /proxy go to the server on :8891
python3 server/server.py --endpoint ...     # the server, in another terminal

pnpm check                                  # svelte-check, TypeScript
pnpm test                                   # unit tests (vitest)
python3 -m unittest discover -s server      # server tests, against a fake speech server
```

```
src/lib/          requests, voices, WAV and transcript formats, audio capture and streaming playback
src/components/   shared UI (Svelte 5)
src/views/        Speak, Voices, Transcribe
server/           the Python server
```

Vite, Svelte 5 and TypeScript, with no runtime dependencies.

### Troubleshooting

| Symptom | Likely cause |
|---|---|
| Header dot is red | The server can't reach the endpoint, or `--key` is wrong. |
| No voices in the menu | The server has no `/v1/audio/voices`; type the voice name instead. |
| A clone sounds unlike the speaker | The transcript doesn't match the clip, or the clip has music or several voices. Use 10–20 s of one clean voice. |
| "Play while it is made" is greyed out | It needs WAV, the only format a browser can play while it streams. |
| Recording doesn't start | The page isn't on `https://` or `localhost`, or the microphone permission was refused. |

## Security

- The server binds to loopback, refuses other origins and hosts, and forwards only the four audio routes, only to the endpoints you configure.
- API keys given to the server never reach the browser.
- Voice samples, takes and transcripts are stored in the SQLite file, readable only by the account that runs the server. Delete a voice, *Clear* the history, or delete the file to remove them.
- Authentication is off until you create an account or configure sign-in. Until then, don't expose it to an untrusted network.

## Contributing

Issues and pull requests are welcome. Please run `pnpm check`, `pnpm test` and the server tests first, and keep the UI minimal: every word and control should earn its place.

## License

[MIT](LICENSE)
