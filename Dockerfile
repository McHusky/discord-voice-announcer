FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/tmp \
    XDG_CACHE_HOME=/tmp/.cache

# FFmpeg decodes the TTS MP3, and libopus enables Discord PCM voice encoding.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libopus0 ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && python -c "import discord, nacl, davey, edge_tts; assert discord.VoiceClient is not None"
COPY bot.py config.py logic.py move_audit.py ./

# Unprivileged runtime. Audio lives only in the /tmp tmpfs from the Unraid template.
USER 65532:65532
CMD ["python", "bot.py"]
