# FLOW MOTION AI

A private, single-user web interface for self-hosted AI video generation. The web app talks to a local [ComfyUI](https://github.com/comfyanonymous/ComfyUI) server. Video generation itself happens on your own compatible GPU machine/server.

## What is included

- Private password login (one configured password; no public sign-up)
- Prompt and negative-prompt form
- 720p target output, landscape/portrait/square dimensions, duration and FPS controls
- Camera-motion prompt presets
- ComfyUI API workflow upload
- Job status queue, saved generation history and protected downloads
- SQLite metadata database and local video output folder
- No application credit counter or paid-credit integration

## Important: generation requires your own AI hardware

This package is the website and orchestration backend. It does **not** include the large video model weights, ComfyUI, custom nodes, or GPU compute. A self-hosted video model and a compatible ComfyUI workflow must be installed separately. 720p generation can require substantial GPU memory; exact requirements depend on the selected model, precision, offloading and workflow.

"Unlimited" means the app does not decrement credits or impose a generation count. It does not mean unlimited compute: GPU capacity, storage, electricity, hosting and model constraints still apply.

## Run the website locally

Python 3.10+ recommended.

### Windows

1. Extract this ZIP.
2. Open the extracted folder.
3. Run `run_windows.bat`.
4. Edit `.env` and change `FLOW_PASSWORD` and `SESSION_SECRET` (restart after editing).
5. Open `http://127.0.0.1:8000`.

### Linux / macOS

```bash
cp .env.example .env
# Edit .env and set a strong FLOW_PASSWORD and SESSION_SECRET
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
set -a && source .env && set +a
uvicorn app:app --host 127.0.0.1 --port 8000
```

Or use Docker Compose after editing the environment values.

## Connect ComfyUI

1. Install and run ComfyUI on a GPU-capable computer.
2. Install a video model and all custom nodes required by the workflow you choose. For example, use a compatible Wan video workflow; check that model's own license and hardware requirements.
3. In ComfyUI, create and test a workflow that generates a video and saves it using a video output node.
4. Export the workflow in **API format** (not the regular UI workflow JSON).
5. In that exported JSON, replace the relevant node input values with these exact placeholders:
   - `{{PROMPT}}`
   - `{{NEGATIVE_PROMPT}}`
   - `{{WIDTH}}`
   - `{{HEIGHT}}`
   - `{{FRAMES}}` (duration × FPS)
   - `{{FPS}}`
   - `{{DURATION}}`
6. Save the edited JSON.
7. Make sure the FLOW MOTION server can reach ComfyUI at `COMFY_URL`. By default it expects `http://127.0.0.1:8188`.
8. Sign in to FLOW MOTION → Studio settings → upload the API workflow JSON.
9. Return to Create video and submit a prompt.

The workflow must produce a video output file (`.mp4`, `.webm`, `.mov`, `.mkv` or `.gif`) in ComfyUI history. If it only creates image frames, the app cannot package them into a video automatically.

### Important workflow notes

- Use the exact placeholders as values in the correct node inputs. For example, a text-encode node's text value can be `{{PROMPT}}`.
- `{{WIDTH}}`, `{{HEIGHT}}`, `{{FRAMES}}`, `{{FPS}}` and `{{DURATION}}` are replaced with numbers when the entire field equals the placeholder.
- Your selected model/workflow may require frame counts to follow a specific rule (for example, a frame count aligned to a temporal stride). Adjust the workflow or app duration/FPS options to match the model.
- Portrait and square output depend on the workflow/model supporting those dimensions. The UI sends the requested width and height; it cannot force a workflow that ignores those values.
- The camera buttons append natural-language camera directions to your prompt; the model must understand camera motion for them to have an effect.

## Storage and privacy

- Job metadata is stored in `data/flow_motion.db`.
- Generated video files are stored in `outputs/`.
- The app has no public registration route. Keep it on localhost or put it behind HTTPS and a secure private network/VPN before accessing it remotely.
- Do not expose the app directly to the public internet without HTTPS, strong secrets and appropriate server hardening.
- Back up `data/` and `outputs/` regularly.
- The default password in `.env.example` is a placeholder. Change it before use.

## Troubleshooting

- **AI engine offline:** confirm ComfyUI is running and `COMFY_URL` is reachable from the FLOW MOTION backend.
- **Workflow not ready:** upload an API-format JSON workflow in Studio settings.
- **No video found:** ensure the workflow's output node writes a video file and the file appears in ComfyUI history.
- **Out of memory:** lower resolution, duration, batch size or use an optimized/quantized model and supported offloading.
- **Generation still running:** large video models can take a long time; the app waits up to `MAX_WAIT_SECONDS`.

## Tech stack

FastAPI, SQLite, vanilla HTML/CSS/JavaScript, ComfyUI HTTP API.
